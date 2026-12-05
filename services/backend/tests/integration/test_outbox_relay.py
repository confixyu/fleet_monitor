"""PostgresDomainEventOutbox and OutboxRelay: delivery at least once, in order, one relay."""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta
from typing import Any

import asyncpg
import psycopg
import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.errors import (
    InvalidTopicError,
    KafkaConnectionError,
    MessageSizeTooLargeError,
    RecordTooLargeError,
)

from fleet.processor.domain.events import DomainEvent
from fleet.processor.infrastructure.outbox_relay import (
    OUTBOX_RELAY_ADVISORY_LOCK_KEY,
    OutboxPublishFailed,
    OutboxRelay,
    OutboxRelayConfig,
)
from fleet.processor.infrastructure.postgres_unit_of_work import PostgresUnitOfWork
from fleet.processor.infrastructure.tracking_event_mappers import TrackingEventMapper
from fleet.processor.interfaces.scheduler.outbox_loop import OutboxLoop, OutboxLoopConfig
from fleet.shared.resilience import BackoffPolicy
from tests.integration.conftest import KafkaBroker, TestDatabase
from tests.integration.kafka_tools import create_topic
from tests.integration.tracking_tools import (
    QUERY_TIMEOUT_S,
    apply_points,
    insert_zone,
    processor_pool,
    rows,
)
from tests.support.tracking import CRITICAL, HERE, make_point, new_tracking

pytestmark = pytest.mark.integration

STATE_TOPIC = "vehicle.state-changed.v1"
ALERT_TOPIC = "alerts.v1"
PARTITIONS = 3
MAPPER = TrackingEventMapper(STATE_TOPIC, ALERT_TOPIC)
PUBLISH_TIMEOUT_S = 3.0
KAFKA_DOWN_TIMEOUT_S = 1.5
READ_TIMEOUT_S = 15.0
STOP_TIMEOUT_S = 5.0
LONG_STOP_MINUTES = 21.0
ENOUGH_FOR_ONE_ALERT = 43  # points every 30 s for 21 minutes
RETENTION = timedelta(hours=24)
STALE_AFTER = timedelta(minutes=5)
FAST_BACKOFF = BackoffPolicy(base_s=0.01, max_s=0.05)
LOOP_CONFIG = OutboxLoopConfig(
    interval_s=0.05,
    purge_interval_s=0.05,
    backoff=FAST_BACKOFF,
)
LOGGER = "fleet.processor.infrastructure.outbox_relay"


def _config(**overrides: Any) -> OutboxRelayConfig:
    fields: dict[str, Any] = {
        "batch_size": 500,
        "publish_timeout_s": PUBLISH_TIMEOUT_S,
        "query_timeout_s": QUERY_TIMEOUT_S,
        "retention": RETENTION,
        "stale_after": STALE_AFTER,
        "purge_batch": 10_000,
        "purge_max_rows": 100_000,
    }
    fields.update(overrides)
    return OutboxRelayConfig(**fields)


class RecordingProducer:
    """Confirms every send at once; fails the first `failures` sends like a broker that is down."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.sent: list[tuple[str, bytes, bytes]] = []

    async def send(self, topic: str, *, value: bytes, key: bytes, **_: Any) -> asyncio.Future[Any]:
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if self.failures > 0:
            self.failures -= 1
            future.set_exception(KafkaConnectionError("broker down"))
        else:
            self.sent.append((topic, key, value))
            future.set_result(object())
        return future


class ScriptedProducer(RecordingProducer):
    """Fails chosen sends (0-based, in the order they are made) and confirms the rest.

    `ack_errors` fail the acknowledgement like a broker answer; `send_errors` raise from `send`
    like the client does when it refuses the record itself.
    """

    def __init__(
        self,
        ack_errors: dict[int, Exception] | None = None,
        send_errors: dict[int, Exception] | None = None,
    ) -> None:
        super().__init__()
        self.ack_errors = ack_errors or {}
        self.send_errors = send_errors or {}
        self.calls = 0

    async def send(self, topic: str, *, value: bytes, key: bytes, **_: Any) -> asyncio.Future[Any]:
        call, self.calls = self.calls, self.calls + 1
        if call in self.send_errors:
            raise self.send_errors[call]
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        if call in self.ack_errors:
            future.set_exception(self.ack_errors[call])
        else:
            self.sent.append((topic, key, value))
            future.set_result(object())
        return future


@pytest.fixture
async def pool(database: TestDatabase) -> AsyncIterator[asyncpg.Pool]:
    async with processor_pool(database, vehicles=2) as connection_pool:
        insert_zone(database, CRITICAL, (HERE.lat, HERE.lon))
        yield connection_pool


def _events(vehicle: int, points: int = ENOUGH_FOR_ONE_ALERT) -> list[DomainEvent]:
    readings = [make_point(30 * n, vehicle=vehicle, speed=1.0) for n in range(points)]
    return apply_points(new_tracking(vehicle), readings)


def _publishable(events: Sequence[DomainEvent]) -> list[uuid.UUID]:
    return [r.event_id for r in map(MAPPER.to_record, events) if r is not None]


async def _commit(pool: asyncpg.Pool, events: Sequence[DomainEvent]) -> None:
    uow = PostgresUnitOfWork(pool, QUERY_TIMEOUT_S, MAPPER)
    async with uow:
        await uow.outbox.add_many(events)
        await uow.commit()


def _pending(database: TestDatabase) -> int:
    return int(
        rows(
            database,
            "SELECT count(*) FROM fleet.outbox WHERE published_at IS NULL AND failed_at IS NULL",
        )[0][0]
    )


def _quarantined(database: TestDatabase) -> list[tuple[Any, ...]]:
    return rows(
        database,
        "SELECT seq, last_error FROM fleet.outbox WHERE failed_at IS NOT NULL ORDER BY seq",
    )


def _published_seqs(database: TestDatabase) -> list[int]:
    return [
        r[0]
        for r in rows(
            database, "SELECT seq FROM fleet.outbox WHERE published_at IS NOT NULL ORDER BY seq"
        )
    ]


def _relay(pool: asyncpg.Pool, producer: Any, **overrides: Any) -> OutboxRelay:
    return OutboxRelay(pool, producer, _config(**overrides))


async def _read_all(
    broker: KafkaBroker, expected: int, topics: Sequence[str] = (STATE_TOPIC, ALERT_TOPIC)
) -> list[Any]:
    consumer = AIOKafkaConsumer(
        bootstrap_servers=broker.bootstrap_servers, enable_auto_commit=False
    )
    await consumer.start()
    try:
        consumer.assign([TopicPartition(t, p) for t in topics for p in range(PARTITIONS)])
        await consumer.seek_to_beginning()
        records: list[Any] = []
        async with asyncio.timeout(READ_TIMEOUT_S):
            while len(records) < expected:
                for batch in (await consumer.getmany(timeout_ms=1000)).values():
                    records.extend(batch)
        return records
    finally:
        await consumer.stop()


def _event_id(value: bytes) -> uuid.UUID:
    """The event id of a message: `event_id` of a state change or `alert_id` of an alert."""
    body = json.loads(value)
    return uuid.UUID(body.get("event_id") or body["alert_id"])


def _message_id(record: Any) -> uuid.UUID:
    return _event_id(record.value)


async def _kafka_producer(broker: KafkaBroker) -> AIOKafkaProducer:
    producer = AIOKafkaProducer(
        bootstrap_servers=broker.bootstrap_servers, acks="all", enable_idempotence=True
    )
    await producer.start()
    return producer


async def _stop(producer: AIOKafkaProducer) -> None:
    with contextlib.suppress(Exception):
        await asyncio.wait_for(producer.stop(), STOP_TIMEOUT_S)


async def test_the_outbox_registers_each_event_once_and_skips_internal_ones(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    expected = _publishable(events)
    assert len(events) > len(expected)  # stop events are internal

    await _commit(pool, events)
    await _commit(pool, events)  # a reprocessed batch repeats the same event ids

    stored = rows(database, "SELECT event_id, topic FROM fleet.outbox ORDER BY seq")
    assert [r[0] for r in stored] == expected
    assert {r[1] for r in stored} == {STATE_TOPIC, ALERT_TOPIC}


async def test_rows_published_are_marked_only_after_the_broker_confirms(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    total = len(_publishable(events))
    producer = RecordingProducer(failures=1)

    with pytest.raises(OutboxPublishFailed):
        await _relay(pool, producer).publish_pending()
    assert _pending(database) == total  # nothing marked: the confirmation failed

    published = await _relay(pool, producer).publish_pending()

    assert published == total
    assert _pending(database) == 0
    # The failed attempt let the rest of the batch through: at least once, never fewer.
    sent = [_event_id(value) for _, _, value in producer.sent]
    assert sent[-total:] == _publishable(events)


async def test_a_backlog_is_drained_in_batches_in_seq_order(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    producer = RecordingProducer()

    published = await _relay(pool, producer, batch_size=4).publish_pending()

    assert published == len(_publishable(events))
    assert [_event_id(value) for _, _, value in producer.sent] == _publishable(events)
    assert _pending(database) == 0


async def test_the_key_of_each_message_is_the_vehicle(pool: asyncpg.Pool) -> None:
    await _commit(pool, _events(2, points=3))
    producer = RecordingProducer()

    await _relay(pool, producer).publish_pending()

    assert {key for _, key, _ in producer.sent} == {str(uuid.UUID(int=2)).encode()}


async def test_the_relay_backs_off_while_kafka_fails_and_publishes_when_it_returns(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    producer = RecordingProducer(failures=3)
    stop = asyncio.Event()
    loop = OutboxLoop(_relay(pool, producer), LOOP_CONFIG, asyncio.Event(), stop)

    task = asyncio.create_task(loop.run())
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            while _pending(database) > 0:  # noqa: ASYNC110 - polling the database
                await asyncio.sleep(0.05)
    finally:
        stop.set()
        await asyncio.wait_for(task, READ_TIMEOUT_S)

    assert producer.failures == 0  # it kept trying until Kafka answered
    sent = [_event_id(value) for _, _, value in producer.sent]
    assert sent[-len(_publishable(events)) :] == _publishable(events)


async def test_a_relay_does_not_publish_while_another_holds_the_lock(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    producer = RecordingProducer()

    async with pool.acquire() as other_relay:
        assert await other_relay.fetchval(
            "SELECT pg_try_advisory_lock($1)", OUTBOX_RELAY_ADVISORY_LOCK_KEY
        )
        skipped = await _relay(pool, producer).publish_pending()
        await other_relay.execute("SELECT pg_advisory_unlock($1)", OUTBOX_RELAY_ADVISORY_LOCK_KEY)

    assert skipped == 0
    assert producer.sent == []
    assert _pending(database) == len(_publishable(events))
    assert await _relay(pool, producer).publish_pending() == len(_publishable(events))


async def test_two_relays_at_once_publish_each_event_once(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    producer = RecordingProducer()

    counts = await asyncio.gather(
        _relay(pool, producer).publish_pending(), _relay(pool, producer).publish_pending()
    )

    assert sum(counts) == len(_publishable(events))
    assert [_event_id(value) for _, _, value in producer.sent] == _publishable(events)


async def test_published_rows_are_purged_after_the_retention_and_pending_ones_never(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))
    await _commit(pool, _events(2, points=3))
    with_state = rows(database, "SELECT seq FROM fleet.outbox ORDER BY seq")
    old, recent, pending = (with_state[0][0], with_state[1][0], with_state[2][0])
    rows_to_age = (
        (old, RETENTION + timedelta(minutes=1)),
        (recent, RETENTION - timedelta(minutes=1)),
    )
    with psycopg.connect(database.conninfo()) as connection:
        for seq, age in rows_to_age:
            connection.execute(
                "UPDATE fleet.outbox SET published_at = now() - %s WHERE seq = %s", (age, seq)
            )

    purged = await _relay(pool, RecordingProducer()).purge_published()

    remaining = [r[0] for r in rows(database, "SELECT seq FROM fleet.outbox ORDER BY seq")]
    assert purged == 1
    assert old not in remaining
    assert {recent, pending} <= set(remaining)


async def test_events_pending_for_too_long_are_logged_as_an_error(
    pool: asyncpg.Pool, database: TestDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    await _commit(pool, _events(1, points=3))
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "UPDATE fleet.outbox SET created_at = now() - %s", (STALE_AFTER + timedelta(minutes=1),)
        )

    with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(OutboxPublishFailed):
        await _relay(pool, RecordingProducer(failures=1)).publish_pending()

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert [r.getMessage() for r in errors] == ["outbox_pending_too_long"]


async def test_fresh_pending_events_do_not_raise_the_alarm(
    pool: asyncpg.Pool, caplog: pytest.LogCaptureFixture
) -> None:
    await _commit(pool, _events(1, points=3))

    with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(OutboxPublishFailed):
        await _relay(pool, RecordingProducer(failures=1)).publish_pending()

    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_a_crash_between_commit_and_publish_is_published_on_restart_with_the_same_ids(
    pool: asyncpg.Pool, database: TestDatabase, kafka_broker: KafkaBroker
) -> None:
    for topic in (STATE_TOPIC, ALERT_TOPIC):
        await create_topic(kafka_broker.bootstrap_servers, topic, PARTITIONS)
    events = _events(1)
    await _commit(pool, events)  # ... and the process dies here, before any publication
    expected = _publishable(events)

    producer = await _kafka_producer(kafka_broker)  # the restarted process
    try:
        published = await _relay(pool, producer).publish_pending()
    finally:
        await _stop(producer)

    assert published == len(expected)
    assert _pending(database) == 0
    records = await _read_all(kafka_broker, len(expected))
    assert sorted(_message_id(r) for r in records) == sorted(expected)
    assert {r.topic for r in records} == {STATE_TOPIC, ALERT_TOPIC}


async def test_events_wait_while_kafka_is_down_and_are_published_when_it_returns(
    pool: asyncpg.Pool, database: TestDatabase, kafka_broker: KafkaBroker
) -> None:
    for topic in (STATE_TOPIC, ALERT_TOPIC):
        await create_topic(kafka_broker.bootstrap_servers, topic, PARTITIONS)
    events = _events(1)
    await _commit(pool, events)
    expected = _publishable(events)
    producer = await _kafka_producer(kafka_broker)
    broker = kafka_broker.container.get_wrapped_container()
    relay = _relay(pool, producer, publish_timeout_s=KAFKA_DOWN_TIMEOUT_S)

    broker.pause()  # the broker stops answering
    try:
        with pytest.raises(OutboxPublishFailed):
            await relay.publish_pending()
        assert _pending(database) == len(expected)  # all still pending
    finally:
        broker.unpause()
    try:
        await relay.publish_pending()
    finally:
        await _stop(producer)

    assert _pending(database) == 0
    records = await _read_all(kafka_broker, len(expected))
    # At least once: a send abandoned while the broker was frozen may also arrive.
    assert {_message_id(r) for r in records} == set(expected)


async def test_events_of_a_vehicle_keep_their_order_and_share_a_partition(
    pool: asyncpg.Pool, kafka_broker: KafkaBroker
) -> None:
    for topic in (STATE_TOPIC, ALERT_TOPIC):
        await create_topic(kafka_broker.bootstrap_servers, topic, PARTITIONS)
    first, second = _events(1), _events(2)
    await _commit(pool, first)
    await _commit(pool, second)
    producer = await _kafka_producer(kafka_broker)
    try:
        await _relay(pool, producer).publish_pending()
    finally:
        await _stop(producer)

    total = len(_publishable(first)) + len(_publishable(second))
    records = await _read_all(kafka_broker, total)
    for vehicle, events in ((1, first), (2, second)):
        mine = [
            r for r in records if json.loads(r.value)["vehicle_id"] == str(uuid.UUID(int=vehicle))
        ]
        state = [r for r in mine if r.topic == STATE_TOPIC]
        expected_state = [
            r.event_id for r in map(MAPPER.to_record, events) if r and r.topic == STATE_TOPIC
        ]
        assert len({r.partition for r in state}) == 1
        ordered = sorted(state, key=lambda r: r.offset)
        assert [_message_id(r) for r in ordered] == expected_state


# M11: order in the retries ---------------------------------------------------------------------


@pytest.mark.parametrize("failing", [0, 1, 5])
async def test_only_the_rows_before_the_first_failure_are_marked_published(
    pool: asyncpg.Pool, database: TestDatabase, failing: int
) -> None:
    await _commit(pool, _events(1))
    total = len(_publishable(_events(1)))
    all_seqs = [r[0] for r in rows(database, "SELECT seq FROM fleet.outbox ORDER BY seq")]
    # The send at position `failing` is refused; every send after it is confirmed by the broker.
    producer = ScriptedProducer(ack_errors={failing: KafkaConnectionError("broker hiccup")})

    with pytest.raises(OutboxPublishFailed):
        await _relay(pool, producer).publish_pending()

    assert _published_seqs(database) == all_seqs[:failing]  # none after the failing one
    assert _pending(database) == total - failing


async def test_the_retry_resumes_from_the_failed_row_and_every_row_goes_out(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    events = _events(1)
    await _commit(pool, events)
    producer = ScriptedProducer(ack_errors={3: KafkaConnectionError("broker hiccup")})
    relay = _relay(pool, producer)
    with pytest.raises(OutboxPublishFailed):
        await relay.publish_pending()

    producer.ack_errors.clear()
    await relay.publish_pending()

    assert _pending(database) == 0
    sent = [_event_id(value) for _, _, value in producer.sent]
    assert set(sent) == set(_publishable(events))  # at least once: none is missing


async def test_a_failure_to_send_stops_the_batch_and_marks_what_came_before(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1))
    total = len(_publishable(_events(1)))
    producer = ScriptedProducer(send_errors={2: KafkaConnectionError("no leader")})

    with pytest.raises(OutboxPublishFailed):
        await _relay(pool, producer).publish_pending()

    assert len(_published_seqs(database)) == 2
    assert _pending(database) == total - 2
    assert producer.calls == 3  # nothing was queued behind the failed send


# M10: quarantine -------------------------------------------------------------------------------

PERMANENT = [
    pytest.param(
        {"ack_errors": {2: MessageSizeTooLargeError()}},
        "MessageSizeTooLargeError",
        id="size-broker",
    ),
    pytest.param(
        {"send_errors": {2: RecordTooLargeError()}}, "RecordTooLargeError", id="size-client"
    ),
    pytest.param(
        {"send_errors": {2: MessageSizeTooLargeError()}},
        "MessageSizeTooLargeError",
        id="size-in-send",
    ),
]


@pytest.mark.parametrize(("failures", "error_name"), PERMANENT)
async def test_a_row_the_broker_always_refuses_is_quarantined_and_the_rest_goes_on(
    pool: asyncpg.Pool,
    database: TestDatabase,
    caplog: pytest.LogCaptureFixture,
    failures: dict[str, Any],
    error_name: str,
) -> None:
    await _commit(pool, _events(1))
    total = len(_publishable(_events(1)))
    all_seqs = [r[0] for r in rows(database, "SELECT seq FROM fleet.outbox ORDER BY seq")]
    producer = ScriptedProducer(**failures)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        published = await _relay(pool, producer).publish_pending()  # does not raise

    assert published == total - 1
    assert _quarantined(database) == [(all_seqs[2], error_name)]
    assert _pending(database) == 0  # the quarantined row is not pending any more
    assert _published_seqs(database) == [s for s in all_seqs if s != all_seqs[2]]
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert [r.getMessage() for r in errors] == ["outbox_row_quarantined"]


async def test_a_quarantined_row_is_not_sent_again_and_is_never_purged(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))
    producer = ScriptedProducer(ack_errors={0: MessageSizeTooLargeError()})
    relay = _relay(pool, producer)
    await relay.publish_pending()
    calls = producer.calls
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "UPDATE fleet.outbox SET failed_at = now() - interval '30 days' "
            "WHERE failed_at IS NOT NULL"
        )

    again = await relay.publish_pending()
    await relay.purge_published()

    assert again == 0
    assert producer.calls == calls  # not sent again
    assert len(_quarantined(database)) == 1  # kept for the operator: purge only takes published


async def test_the_relay_counts_the_quarantined_rows(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))
    relay = _relay(pool, ScriptedProducer(ack_errors={0: MessageSizeTooLargeError()}))
    assert await relay.count_quarantined() == 0

    await relay.publish_pending()

    assert await relay.count_quarantined() == 1


async def test_the_loop_reports_the_quarantined_rows_for_health(
    pool: asyncpg.Pool,
) -> None:
    await _commit(pool, _events(1, points=3))
    stop = asyncio.Event()
    relay = _relay(pool, ScriptedProducer(ack_errors={0: MessageSizeTooLargeError()}))
    loop = OutboxLoop(relay, LOOP_CONFIG, asyncio.Event(), stop)

    task = asyncio.create_task(loop.run())
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            while loop.quarantined_rows < 1:  # noqa: ASYNC110 - polls the loop
                await asyncio.sleep(0.05)
    finally:
        stop.set()
        await asyncio.wait_for(task, READ_TIMEOUT_S)

    assert loop.quarantined_rows == 1


async def test_a_transient_failure_never_quarantines_and_a_permanent_one_behind_it_waits(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    """Nothing after the first transient failure is decided in this pass, not even a quarantine."""
    await _commit(pool, _events(1))
    producer = ScriptedProducer(
        ack_errors={1: KafkaConnectionError("down"), 3: MessageSizeTooLargeError()}
    )

    with pytest.raises(OutboxPublishFailed):
        await _relay(pool, producer).publish_pending()

    assert _quarantined(database) == []
    assert len(_published_seqs(database)) == 1


async def test_an_invalid_topic_is_a_failure_of_the_cycle_not_of_the_row(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    """A missing topic is configuration: it heals when the topic exists, so no event is lost."""
    await _commit(pool, _events(1))
    producer = ScriptedProducer(ack_errors={2: InvalidTopicError()})

    with pytest.raises(OutboxPublishFailed):
        await _relay(pool, producer).publish_pending()

    assert _quarantined(database) == []
    assert len(_published_seqs(database)) == 2  # the queue is blocked at the third row
    assert _pending(database) == len(_publishable(_events(1))) - 2


async def test_quarantine_stores_the_error_type_and_never_the_payload(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))

    await _relay(
        pool, ScriptedProducer(ack_errors={0: MessageSizeTooLargeError("secret-4.6533")})
    ).publish_pending()

    [(_, last_error)] = _quarantined(database)
    assert last_error == "MessageSizeTooLargeError"


# M8: purge in batches --------------------------------------------------------------------------


def _insert_published_rows(database: TestDatabase, count: int, age: timedelta) -> None:
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.outbox (event_id, topic, partition_key, payload, published_at) "
            "SELECT gen_random_uuid(), 't', gen_random_uuid(), '{}'::jsonb, now() - %s "
            "FROM generate_series(1, %s)",
            (age, count),
        )


def _outbox_rows(database: TestDatabase) -> int:
    return int(rows(database, "SELECT count(*) FROM fleet.outbox")[0][0])


async def test_a_purge_larger_than_a_batch_deletes_everything_in_several_statements(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    aged = RETENTION + timedelta(hours=1)
    _insert_published_rows(database, 12_000, aged)
    _insert_published_rows(database, 5, RETENTION - timedelta(hours=1))  # still inside

    purged = await _relay(pool, RecordingProducer(), purge_batch=5_000).purge_published()

    assert purged == 12_000  # three batches: one statement with LIMIT 5000 would delete 5000
    assert _outbox_rows(database) == 5


async def test_one_purge_pass_stops_at_the_row_cap_and_the_next_one_goes_on(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    _insert_published_rows(database, 35, RETENTION + timedelta(hours=1))
    relay = _relay(pool, RecordingProducer(), purge_batch=10, purge_max_rows=20)

    assert await relay.purge_published() == 20
    assert _outbox_rows(database) == 15
    assert await relay.purge_published() == 15
    assert _outbox_rows(database) == 0
    assert await relay.purge_published() == 0


async def test_the_purge_takes_the_oldest_sequence_first_and_leaves_pending_rows(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))  # pending rows, lowest seq
    _insert_published_rows(database, 6, RETENTION + timedelta(hours=1))

    purged = await _relay(pool, RecordingProducer(), purge_batch=4).purge_published()

    assert purged == 6
    assert _pending(database) == len(_publishable(_events(1, points=3)))


# m25: the session lock goes back with the connection -------------------------------------------


def _lock_is_free(database: TestDatabase) -> bool:
    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        row = connection.execute(
            "SELECT pg_try_advisory_lock(%s)", (OUTBOX_RELAY_ADVISORY_LOCK_KEY,)
        ).fetchone()
        assert row is not None
        if row[0]:
            connection.execute("SELECT pg_advisory_unlock(%s)", (OUTBOX_RELAY_ADVISORY_LOCK_KEY,))
        return bool(row[0])


async def test_a_session_lock_left_on_a_connection_is_released_when_the_pool_takes_it_back(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    """The relay unlocks explicitly; this proves the safety net behind it (asyncpg resets the
    session when a connection returns to the pool), which the comment in the relay relies on."""
    async with pool.acquire() as connection:
        assert await connection.fetchval(
            "SELECT pg_try_advisory_lock($1)", OUTBOX_RELAY_ADVISORY_LOCK_KEY
        )
        assert not _lock_is_free(database)  # held while the connection is out

    assert _lock_is_free(database)


async def test_cancelling_the_relay_in_the_middle_of_a_publication_frees_the_lock(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    await _commit(pool, _events(1, points=3))

    class NeverConfirms(RecordingProducer):
        async def send(self, *args: Any, **kwargs: Any) -> asyncio.Future[Any]:
            return asyncio.get_running_loop().create_future()  # no acknowledgement, ever

    task = asyncio.create_task(
        _relay(pool, NeverConfirms(), publish_timeout_s=60).publish_pending()
    )
    async with asyncio.timeout(READ_TIMEOUT_S):
        while _lock_is_free(database):  # noqa: ASYNC110 - polling the database
            await asyncio.sleep(0.02)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    assert _lock_is_free(database)
    assert _pending(database) > 0
