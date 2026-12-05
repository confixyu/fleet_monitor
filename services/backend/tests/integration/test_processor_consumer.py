"""TelemetryConsumer against a real Kafka broker: commits, restarts, bad messages, DB outages."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, ConsumerRebalanceListener, TopicPartition

from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.infrastructure.kafka_dead_letter_queue import KafkaDeadLetterQueue
from fleet.processor.interfaces.http.health import WorkerFailureWatch, create_health_app
from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.dead_letter_queue import InMemoryDeadLetterQueue
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import build_process_batch
from tests.integration.conftest import KafkaBroker
from tests.integration.kafka_tools import create_topic
from tests.support.telemetry_messages import message_without_vehicle_id, point_message

TOPIC = "telemetry.raw.v1"
DLQ_TOPIC = "telemetry.raw.dlq.v1"
GROUP = "processor"
PARTITIONS = 3
WAIT_TIMEOUT_S = 30.0
POLL_INTERVAL_S = 0.05
SETTLE_S = 1.0
# Fast backoff: the policy is the production one, only the time scale changes.
TEST_BACKOFF = BackoffPolicy(base_s=0.01, max_s=0.05)
CONFIG = ConsumerConfig(
    max_records=500, timeout_ms=200, retry_backoff=TEST_BACKOFF, paused_reminder_s=60.0
)
# R6 test: group timings far below production so the outage outlasts `max_poll_interval_ms`
# in seconds. 6 s is the broker's minimum session timeout.
SHORT_MAX_POLL_MS = 3000
SHORT_SESSION_MS = 6000
OUTAGE_S = 2 * SHORT_MAX_POLL_MS / 1000

pytestmark = pytest.mark.integration


class ProcessCrash(Exception):  # noqa: N818 - simulates the process dying
    """Raised by a history to simulate the process dying right after it stored a batch."""


class CrashAfterAppend:
    """Stores the batch and then 'dies', so the offsets are never committed."""

    def __init__(self, inner: InMemoryTelemetryHistory) -> None:
        self._inner = inner

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        await self._inner.append_many(points)
        raise ProcessCrash


class StopWhileAppending:
    """Delivers SIGTERM (sets `stop`) while the batch is being stored."""

    def __init__(self, inner: InMemoryTelemetryHistory, stop: asyncio.Event) -> None:
        self._inner = inner
        self._stop = stop

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        self._stop.set()
        return await self._inner.append_many(points)


@dataclass
class CommitSpy:
    """Wraps the real consumer and notes each commit with the rows stored at that moment."""

    consumer: AIOKafkaConsumer
    history: InMemoryTelemetryHistory
    rows_at_commit: list[int] = field(default_factory=list)
    dlq: InMemoryDeadLetterQueue | None = None
    letters_at_commit: list[int] = field(default_factory=list)

    async def getmany(self, *partitions: Any, **kwargs: Any) -> Any:
        return await self.consumer.getmany(*partitions, **kwargs)

    async def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        self.rows_at_commit.append(len(self.history.rows))
        self.letters_at_commit.append(len(self.dlq.letters) if self.dlq else 0)
        await self.consumer.commit(dict(offsets))

    def pause(self, *partitions: TopicPartition) -> None:
        self.consumer.pause(*partitions)

    def resume(self, *partitions: TopicPartition) -> None:
        self.consumer.resume(*partitions)

    def assignment(self) -> set[TopicPartition]:
        assigned: set[TopicPartition] = self.consumer.assignment()
        return assigned

    def seek(self, partition: TopicPartition, offset: int) -> None:
        self.consumer.seek(partition, offset)


@pytest.fixture
async def broker(kafka_broker: KafkaBroker) -> KafkaBroker:
    await create_topic(kafka_broker.bootstrap_servers, TOPIC, PARTITIONS)
    await create_topic(kafka_broker.bootstrap_servers, DLQ_TOPIC, PARTITIONS)
    return kafka_broker


@pytest.fixture
async def producer(broker: KafkaBroker) -> AsyncIterator[AIOKafkaProducer]:
    kafka_producer = AIOKafkaProducer(bootstrap_servers=broker.bootstrap_servers)
    await kafka_producer.start()
    yield kafka_producer
    await kafka_producer.stop()


class RevocationCounter(ConsumerRebalanceListener):  # type: ignore[misc]
    """Counts how many times the group took partitions away from this member."""

    def __init__(self) -> None:
        self.revoked = 0

    async def on_partitions_revoked(self, revoked: Any) -> None:
        if revoked:
            self.revoked += 1

    async def on_partitions_assigned(self, assigned: Any) -> None:
        return None


async def _start_consumer(
    broker: KafkaBroker, listener: RevocationCounter | None = None, **timings: int
) -> AIOKafkaConsumer:
    consumer = AIOKafkaConsumer(
        bootstrap_servers=broker.bootstrap_servers,
        group_id=GROUP,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        **timings,
    )
    consumer.subscribe([TOPIC], listener=listener)
    await consumer.start()
    return consumer


async def _wait_for(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(WAIT_TIMEOUT_S):
        while not condition():  # noqa: ASYNC110 - polls plain in-memory state
            await asyncio.sleep(POLL_INTERVAL_S)


async def _committed(broker: KafkaBroker, partition: int) -> int | None:
    reader = await _start_consumer(broker)
    try:
        committed: int | None = await reader.committed(TopicPartition(TOPIC, partition))
        return committed
    finally:
        await reader.stop()


async def _committed_total(broker: KafkaBroker) -> int:
    offsets = [await _committed(broker, p) for p in range(PARTITIONS)]
    return sum(offset or 0 for offset in offsets)


async def _publish(producer: AIOKafkaProducer, vehicle: int, count: int) -> None:
    for second in range(count):
        await producer.send_and_wait(
            TOPIC, point_message(vehicle, second), key=f"vehicle-{vehicle}".encode()
        )


async def _run_until(
    consumer: TelemetryConsumer, stop: asyncio.Event, done: Callable[[], bool]
) -> None:
    task = asyncio.create_task(consumer.run())
    try:
        await _wait_for(done)
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)


async def test_restart_in_the_middle_of_a_batch_loses_and_duplicates_nothing(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    for vehicle in range(4):
        await _publish(producer, vehicle, 5)
    history = InMemoryTelemetryHistory()

    # First run: the batch is stored, then the process dies before committing.
    first = await _start_consumer(broker)
    crashing = TelemetryConsumer(
        first,
        build_process_batch(CrashAfterAppend(history)),
        InMemoryDeadLetterQueue(),
        CONFIG,
        asyncio.Event(),
    )
    with pytest.raises(ProcessCrash):
        await crashing.run()
    await first.stop()
    assert len(history.rows) == 20
    assert await _committed_total(broker) == 0

    # Second run: the same messages come back and the history absorbs them as duplicates.
    second = await _start_consumer(broker)
    stop = asyncio.Event()
    survivor = TelemetryConsumer(
        second, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
    )
    reprocessed_calls = history.calls
    try:
        await _run_until(survivor, stop, lambda: history.calls > reprocessed_calls)
    finally:
        await second.stop()

    assert len(history.rows) == 20
    assert await _committed_total(broker) == 20


async def _read_dlq(broker: KafkaBroker, expected: int) -> list[Any]:
    reader = AIOKafkaConsumer(
        DLQ_TOPIC,
        bootstrap_servers=broker.bootstrap_servers,
        auto_offset_reset="earliest",
        group_id=None,
    )
    await reader.start()
    try:
        found: list[Any] = []
        async with asyncio.timeout(WAIT_TIMEOUT_S):
            while len(found) < expected:
                for records in (await reader.getmany(timeout_ms=500)).values():
                    found.extend(records)
        return found
    finally:
        await reader.stop()


async def test_invalid_message_goes_to_the_dlq_with_headers_and_the_partition_continues(
    broker: KafkaBroker, producer: AIOKafkaProducer, caplog: pytest.LogCaptureFixture
) -> None:
    # Explicit partitions: 0 gets valid, invalid, valid; 1 gets only valid messages.
    bad = message_without_vehicle_id(1, 1)
    await producer.send_and_wait(TOPIC, point_message(1, 0), key=b"a", partition=0)
    await producer.send_and_wait(TOPIC, bad, key=b"a", partition=0)
    await producer.send_and_wait(TOPIC, point_message(1, 2), key=b"a", partition=0)
    for second in range(4):
        await producer.send_and_wait(TOPIC, point_message(2, second), key=b"b", partition=1)
    history = InMemoryTelemetryHistory()
    consumer = await _start_consumer(broker)
    stop = asyncio.Event()
    dlq_producer = AIOKafkaProducer(bootstrap_servers=broker.bootstrap_servers, acks="all")
    await dlq_producer.start()
    processor = TelemetryConsumer(
        consumer,
        build_process_batch(history),
        KafkaDeadLetterQueue(dlq_producer, DLQ_TOPIC, WAIT_TIMEOUT_S),
        CONFIG,
        stop,
    )

    caplog.set_level(logging.INFO)
    try:
        await _run_until(processor, stop, lambda: len(history.rows) == 6)
        await asyncio.sleep(SETTLE_S)  # time for the partition to wrongly stay held back
        paused = consumer.paused()
    finally:
        await consumer.stop()
        await dlq_producer.stop()

    assert len(history.rows) == 6  # both valid messages of partition 0 and the 4 of partition 1
    assert paused == set()  # the bad message held nothing back
    assert await _committed(broker, 0) == 3  # past the bad message
    assert await _committed(broker, 1) == 4
    [letter] = await _read_dlq(broker, 1)
    assert letter.value == bad  # the original bytes
    headers = {name: value.decode() for name, value in letter.headers}
    assert headers["error.stage"] == "deserialization"
    assert "vehicle_id" in headers["error.reason"]
    assert (headers["original.partition"], headers["original.offset"]) == ("0", "1")
    logged = repr([record.__dict__ for record in caplog.records])
    assert "4.6533" not in logged  # no coordinates
    assert str(uuid.UUID(int=1001)) not in logged  # no content of the message


async def test_dlq_down_and_recovered_delivers_the_letter_and_commits_after(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    await producer.send_and_wait(TOPIC, point_message(1, 0), key=b"a", partition=0)
    await producer.send_and_wait(TOPIC, message_without_vehicle_id(1, 1), key=b"a", partition=0)
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue(failures=10**9)
    consumer = await _start_consumer(broker)
    spy = CommitSpy(consumer, history, dlq=dlq)
    stop = asyncio.Event()
    processor = TelemetryConsumer(spy, build_process_batch(history), dlq, CONFIG, stop)

    task = asyncio.create_task(processor.run())
    try:
        await _wait_for(lambda: dlq.calls >= 3)  # the queue is down and being retried
        await asyncio.sleep(SETTLE_S)
        assert not spy.letters_at_commit  # nothing committed while the letter is unconfirmed
        dlq.fail_next(0)  # the queue is back
        await _wait_for(lambda: len(dlq.letters) == 1 and bool(spy.letters_at_commit))
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)
        await consumer.stop()

    assert len(history.rows) == 1
    assert spy.letters_at_commit == [1]  # the commit came after the DLQ confirmed
    assert await _committed_total(broker) == 2


async def test_member_joining_during_a_dlq_outage_loses_no_message(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    """AUD-012: the DLQ wait is a modified loop; a rebalance under it must not skip messages."""
    vehicles, per_vehicle = 6, 5
    for vehicle in range(vehicles):
        await _publish(producer, vehicle, per_vehicle)
    for partition in range(PARTITIONS):  # one invalid message in every partition
        await producer.send_and_wait(
            TOPIC, message_without_vehicle_id(9, partition), key=b"x", partition=partition
        )
    valid, invalid = vehicles * per_vehicle, PARTITIONS
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue(failures=10**9)
    first = await _start_consumer(broker)
    stop = asyncio.Event()
    first_task = asyncio.create_task(
        TelemetryConsumer(first, build_process_batch(history), dlq, CONFIG, stop).run()
    )
    second: AIOKafkaConsumer | None = None
    second_task: asyncio.Task[None] | None = None
    try:
        await _wait_for(lambda: dlq.calls >= 2)  # the queue is down
        second = await _start_consumer(broker)  # joins: the group rebalances under the outage
        second_task = asyncio.create_task(
            TelemetryConsumer(second, build_process_batch(history), dlq, CONFIG, stop).run()
        )
        await asyncio.sleep(SETTLE_S)
        dlq.fail_next(0)  # the queue is back
        await _wait_for(lambda: len(history.rows) == valid)
        await _wait_for(lambda: len({(m.partition, m.offset) for m in dlq.letters}) == invalid)
        await _wait_for(lambda: not first.paused() and not second.paused())
    finally:
        stop.set()
        tasks = [first_task] + ([second_task] if second_task else [])
        await asyncio.wait_for(asyncio.gather(*tasks), WAIT_TIMEOUT_S)
        await first.stop()
        if second is not None:
            await second.stop()

    assert len(history.rows) == valid
    assert await _committed_total(broker) == valid + invalid


async def test_database_down_and_recovered_persists_everything_and_commits_after(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    await _publish(producer, 1, 6)
    history = InMemoryTelemetryHistory(failures=3)
    consumer = await _start_consumer(broker)
    spy = CommitSpy(consumer, history)
    stop = asyncio.Event()
    processor = TelemetryConsumer(
        spy, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
    )

    try:
        await _run_until(
            processor, stop, lambda: len(history.rows) == 6 and bool(spy.rows_at_commit)
        )
    finally:
        await consumer.stop()

    assert history.calls >= 4  # three failures, then the successful retry
    assert all(rows > 0 for rows in spy.rows_at_commit)  # never committed before storing
    assert await _committed_total(broker) == 6


async def test_sigterm_with_a_batch_in_progress_finishes_and_commits_it(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    await _publish(producer, 1, 5)
    history = InMemoryTelemetryHistory()
    consumer = await _start_consumer(broker)
    stop = asyncio.Event()
    processor = TelemetryConsumer(
        consumer,
        build_process_batch(StopWhileAppending(history, stop)),
        InMemoryDeadLetterQueue(),
        CONFIG,
        stop,
    )

    try:
        await asyncio.wait_for(processor.run(), WAIT_TIMEOUT_S)
    finally:
        await consumer.stop()

    assert len(history.rows) == 5
    assert await _committed_total(broker) == 5


async def test_sigterm_while_the_database_is_down_exits_without_committing(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    await _publish(producer, 1, 3)
    history = InMemoryTelemetryHistory(failures=10**9)
    consumer = await _start_consumer(broker)
    stop = asyncio.Event()
    processor = TelemetryConsumer(
        consumer, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
    )

    try:
        await _run_until(processor, stop, lambda: history.calls >= 2)
    finally:
        await consumer.stop()

    assert not history.rows
    assert await _committed_total(broker) == 0


async def test_database_down_longer_than_max_poll_interval_keeps_the_assignment(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    """R6: the loop keeps polling while the database is down, so the group never evicts it."""
    await _publish(producer, 1, 6)
    await _publish(producer, 2, 6)
    history = InMemoryTelemetryHistory(failures=10**9)
    listener = RevocationCounter()
    consumer = await _start_consumer(
        broker,
        listener,
        max_poll_interval_ms=SHORT_MAX_POLL_MS,
        session_timeout_ms=SHORT_SESSION_MS,
    )
    assignment_before = consumer.assignment()
    stop = asyncio.Event()
    processor = TelemetryConsumer(
        consumer, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
    )

    task = asyncio.create_task(processor.run())
    try:
        await _wait_for(lambda: history.calls >= 2)
        await asyncio.sleep(OUTAGE_S + 1)  # the database stays down past max_poll_interval_ms
        assignment_during = consumer.assignment()
        history.fail_next(0)  # the database is back
        await _wait_for(lambda: len(history.rows) == 12)
        await _wait_for(lambda: not consumer.paused())  # resumed after recovery
    finally:
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)
        await consumer.stop()

    assert listener.revoked == 0  # never left the group, so nothing was reassigned
    assert assignment_during == assignment_before
    assert len(history.rows) == 12  # persisted without duplicates
    assert await _committed_total(broker) == 12


async def test_member_joining_during_an_outage_loses_no_message(
    broker: KafkaBroker, producer: AIOKafkaProducer
) -> None:
    """N1: a rebalance during the outage gives fresh partition states; nothing may be skipped."""
    vehicles = 6
    per_vehicle = 5
    for vehicle in range(vehicles):
        await _publish(producer, vehicle, per_vehicle)
    total = vehicles * per_vehicle
    history = InMemoryTelemetryHistory(failures=10**9)
    first = await _start_consumer(broker)
    stop = asyncio.Event()
    first_processor = TelemetryConsumer(
        first, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
    )
    first_task = asyncio.create_task(first_processor.run())
    second: AIOKafkaConsumer | None = None
    second_task: asyncio.Task[None] | None = None
    try:
        await _wait_for(lambda: history.calls >= 2)  # the database is down
        second = await _start_consumer(broker)  # joins: the group rebalances under the outage
        second_processor = TelemetryConsumer(
            second, build_process_batch(history), InMemoryDeadLetterQueue(), CONFIG, stop
        )
        second_task = asyncio.create_task(second_processor.run())
        await asyncio.sleep(SETTLE_S)
        history.fail_next(0)  # the database is back
        await _wait_for(lambda: len(history.rows) == total)
        await _wait_for(lambda: not first.paused() and not second.paused())
        await _wait_for(lambda: len(history.rows) == total)
    finally:
        stop.set()
        tasks = [first_task] + ([second_task] if second_task else [])
        await asyncio.wait_for(asyncio.gather(*tasks), WAIT_TIMEOUT_S)
        await first.stop()
        if second is not None:
            await second.stop()

    assert len(history.rows) == total  # every message persisted (the history keys rows by event)
    assert await _committed_total(broker) == total


async def test_paused_partition_turns_health_degraded_and_is_logged_again(
    broker: KafkaBroker, producer: AIOKafkaProducer, caplog: pytest.LogCaptureFixture
) -> None:
    """R4: a partition held back by a rejected batch is visible without reading logs."""
    await producer.send_and_wait(TOPIC, point_message(1, 0), key=b"a", partition=0)
    history = InMemoryTelemetryHistory()
    history.reject_with("23505")
    consumer = await _start_consumer(broker)
    stop = asyncio.Event()
    config = ConsumerConfig(
        max_records=500, timeout_ms=200, retry_backoff=TEST_BACKOFF, paused_reminder_s=0.5
    )
    processor = TelemetryConsumer(
        consumer, build_process_batch(history), InMemoryDeadLetterQueue(), config, stop
    )
    app = create_health_app(lambda: True, processor.paused_partitions, WorkerFailureWatch(10))

    caplog.set_level(logging.INFO)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            assert (await http.get("/health")).status_code == 200  # before the bad batch
            await _run_until(
                processor,
                stop,
                lambda: (
                    len([r for r in caplog.records if r.getMessage() == "partitions_still_paused"])
                    >= 2
                ),
            )
            response = await http.get("/health")
    finally:
        await consumer.stop()

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "paused_partitions": [f"{TOPIC}:0"]}
    reminder = next(r for r in caplog.records if r.getMessage() == "partitions_still_paused")
    assert reminder.levelno == logging.ERROR
