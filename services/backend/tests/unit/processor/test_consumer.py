"""TelemetryConsumer loop with fakes: duplicate, out-of-order and invalid messages."""

import asyncio
import logging
from collections.abc import Sequence

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import KafkaError

from fleet.processor.application.use_cases.process_telemetry_batch import ProcessTelemetryBatch
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.kafka_client import TOPIC, FakeKafkaClient
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.support.telemetry_messages import message_without_vehicle_id, point_message

pytestmark = pytest.mark.unit

REMINDER_S = 60.0
CONFIG = ConsumerConfig(
    max_records=500,
    timeout_ms=200,
    db_backoff=BackoffPolicy(base_s=0.001, max_s=0.002),
    paused_reminder_s=REMINDER_S,
)


class FakeMonotonic:
    """A clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _consumer(
    client: FakeKafkaClient,
    history: InMemoryTelemetryHistory,
    stop: asyncio.Event | None = None,
    monotonic: FakeMonotonic | None = None,
) -> TelemetryConsumer:
    return TelemetryConsumer(
        client,
        ProcessTelemetryBatch(history),
        CONFIG,
        stop or asyncio.Event(),
        monotonic or FakeMonotonic(),
    )


def _tp(partition: int) -> TopicPartition:
    return TopicPartition(TOPIC, partition)


class OrderRecordingHistory(InMemoryTelemetryHistory):
    """Notes whether anything had been committed when the batch was stored."""

    def __init__(self, client: FakeKafkaClient) -> None:
        super().__init__()
        self._client = client
        self.commits_seen_at_append: list[int] = []

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        self.commits_seen_at_append.append(len(self._client.commits))
        return await super().append_many(points)


async def test_batch_is_stored_and_then_committed_per_partition() -> None:
    client = FakeKafkaClient()
    history = OrderRecordingHistory(client)
    client.queue_multi_poll(
        {0: [point_message(1, 0), point_message(1, 1)], 1: [point_message(2, 0)]}
    )

    await _consumer(client, history).run_once()

    assert len(history.rows) == 3
    assert history.commits_seen_at_append == [0]  # stored before any commit
    assert client.commits == [{_tp(0): 2, _tp(1): 1}]  # next offset of each partition


async def test_duplicate_message_is_stored_once_and_still_committed() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.queue_poll(0, point_message(1, 0), point_message(1, 0))

    await _consumer(client, history).run_once()

    assert len(history.rows) == 1
    assert client.commits == [{_tp(0): 2}]


async def test_out_of_order_messages_are_all_stored() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.queue_poll(0, point_message(1, 30), point_message(1, 10), point_message(1, 20))

    await _consumer(client, history).run_once()

    assert len(history.rows) == 3
    assert client.commits == [{_tp(0): 3}]


async def test_invalid_message_pauses_its_partition_and_commits_only_what_precedes_it() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.queue_multi_poll(
        {
            0: [point_message(1, 0), message_without_vehicle_id(1, 1), point_message(1, 2)],
            1: [point_message(2, 0)],
        }
    )

    await _consumer(client, history).run_once()

    assert len(history.rows) == 2  # the valid one before it, and the other partition's
    assert client.paused == [_tp(0)]
    assert client.commits == [{_tp(0): 1, _tp(1): 1}]


async def test_invalid_message_first_in_its_partition_commits_nothing_for_it() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.queue_poll(0, message_without_vehicle_id(1, 0), point_message(1, 1))

    await _consumer(client, history).run_once()

    assert not history.rows
    assert client.paused == [_tp(0)]
    assert client.commits == []


async def test_tombstone_is_treated_as_invalid() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.queue_poll(0, None)

    await _consumer(client, history).run_once()

    assert client.paused == [_tp(0)]
    assert client.commits == []


async def test_database_failure_is_retried_without_committing_in_between() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory(failures=3)
    client.queue_poll(0, point_message(1, 0))

    await _consumer(client, history).run_once()

    assert history.calls == 4
    assert len(history.rows) == 1
    assert client.commits == [{_tp(0): 1}]  # one commit, after the retry succeeded


async def test_empty_poll_does_nothing() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()

    await _consumer(client, history).run_once()

    assert history.calls == 0
    assert client.commits == []


async def test_stop_while_the_database_is_down_exits_without_committing() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory(failures=10**9)
    client.queue_poll(0, point_message(1, 0))
    stop = asyncio.Event()
    consumer = _consumer(client, history, stop)

    task = asyncio.create_task(consumer.run())
    while history.calls < 2:  # noqa: ASYNC110 - polls a counter of the fake
        await asyncio.sleep(0.001)
    stop.set()
    await asyncio.wait_for(task, 5)

    assert client.commits == []


class PausedStateRecordingHistory(InMemoryTelemetryHistory):
    """Notes which partitions were paused at each attempt to store."""

    def __init__(self, client: FakeKafkaClient, *, failures: int) -> None:
        super().__init__(failures=failures)
        self._client = client
        self.paused_at_call: list[set[TopicPartition]] = []

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        self.paused_at_call.append(self._client.paused_now)
        return await super().append_many(points)


async def test_database_outage_pauses_every_assigned_partition_and_keeps_polling() -> None:
    client = FakeKafkaClient(assigned=(0, 1, 2))
    history = PausedStateRecordingHistory(client, failures=3)
    client.queue_poll(0, point_message(1, 0))
    polls_before = client.getmany_calls

    await _consumer(client, history).run_once()

    everything = {_tp(0), _tp(1), _tp(2)}
    assert history.paused_at_call[0] == set()  # the first attempt runs before any outage
    assert history.paused_at_call[1:] == [everything] * 3  # then all of them are paused
    assert client.getmany_calls - polls_before >= 1 + 3  # the poll plus one per retry wait
    assert client.paused_now == set()  # resumed on recovery
    assert client.commits == [{_tp(0): 1}]


async def test_recovery_does_not_resume_a_partition_paused_for_an_invalid_message() -> None:
    client = FakeKafkaClient(assigned=(0, 1))
    history = InMemoryTelemetryHistory(failures=2)
    client.queue_multi_poll({0: [message_without_vehicle_id(1, 0)], 1: [point_message(2, 0)]})

    await _consumer(client, history).run_once()

    assert client.paused_now == {_tp(0)}
    assert _tp(0) not in client.resumed
    assert client.commits == [{_tp(1): 1}]


async def test_records_of_a_partition_assigned_during_an_outage_are_kept_for_recovery() -> None:
    client = FakeKafkaClient(assigned=(0,))
    history = OrderRecordingHistory(client)
    history.fail_next(3)
    client.queue_poll(0, point_message(1, 0))
    # A rebalance during the second retry wait brings partition 5, which already has records.
    client.queue_poll(5, point_message(5, 0), point_message(5, 1))

    def rebalance() -> None:
        client.assign(5)

    client.run_before_getmany(3, rebalance)  # 1: poll, 2: first wait, 3: second wait
    consumer = _consumer(client, history)

    await consumer.run_once()
    assert client.commits == [{_tp(0): 1}]  # nothing of partition 5 committed or stored yet
    assert len(history.rows) == 1
    assert _tp(5) not in client.paused_now  # resumed on recovery

    await consumer.run_once()

    assert len(history.rows) == 3
    assert client.commits == [{_tp(0): 1}, {_tp(5): 2}]


async def test_records_returned_during_an_outage_are_not_skipped() -> None:
    client = FakeKafkaClient(assigned=(0,), deliver_paused=True)
    history = InMemoryTelemetryHistory(failures=2)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    consumer = _consumer(client, history)

    await consumer.run_once()
    await consumer.run_once()

    assert (_tp(0), 1) in client.seeks  # the position was put back before the lost records
    assert len(history.rows) == 2
    assert client.commits == [{_tp(0): 1}, {_tp(0): 2}]


async def test_partition_lost_in_a_rebalance_is_no_longer_reported_as_paused() -> None:
    client = FakeKafkaClient(assigned=(0, 1))
    consumer = _consumer(client, InMemoryTelemetryHistory())
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    await consumer.run_once()
    assert consumer.paused_partitions() == [f"{TOPIC}:0"]

    client.unassign(0)
    await consumer.run_once()

    assert consumer.paused_partitions() == []


async def test_invalid_message_is_visible_as_a_paused_partition() -> None:
    client = FakeKafkaClient()
    consumer = _consumer(client, InMemoryTelemetryHistory())
    assert consumer.paused_partitions() == []
    client.queue_poll(1, message_without_vehicle_id(1, 0))

    await consumer.run_once()

    assert consumer.paused_partitions() == [f"{TOPIC}:1"]


async def test_paused_partition_is_reported_again_periodically_at_error_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKafkaClient()
    clock = FakeMonotonic()
    consumer = _consumer(client, InMemoryTelemetryHistory(), monotonic=clock)
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    await consumer.run_once()
    caplog.set_level(logging.INFO)

    clock.now += REMINDER_S - 1
    await consumer.run_once()
    assert not [r for r in caplog.records if r.getMessage() == "partitions_still_paused"]

    clock.now += 2
    await consumer.run_once()
    reminders = [r for r in caplog.records if r.getMessage() == "partitions_still_paused"]
    assert len(reminders) == 1
    assert reminders[0].levelno == logging.ERROR
    assert reminders[0].fields["partitions"] == [f"{TOPIC}:0"]  # type: ignore[attr-defined]

    await consumer.run_once()  # the interval starts over after each reminder
    assert len([r for r in caplog.records if r.getMessage() == "partitions_still_paused"]) == 1


@pytest.mark.parametrize("sqlstate", ["22P02", "22003", "23502", "23505"])
async def test_persistent_data_error_pauses_the_batch_partitions_without_dying(
    sqlstate: str, caplog: pytest.LogCaptureFixture
) -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.reject_with(sqlstate)
    client.queue_multi_poll(
        {0: [point_message(1, 0), point_message(1, 1)], 1: [point_message(2, 0)]}
    )
    caplog.set_level(logging.INFO)
    consumer = _consumer(client, history)

    await consumer.run_once()  # does not raise

    assert client.commits == []
    assert client.paused_now == {_tp(0), _tp(1)}
    assert consumer.paused_partitions() == [f"{TOPIC}:0", f"{TOPIC}:1"]
    logged = [r for r in caplog.records if r.getMessage() == "batch_rejected_by_database"]
    assert sorted((r.fields["partition"], r.fields["offset"]) for r in logged) == [  # type: ignore[attr-defined]
        (0, 0),
        (1, 0),
    ]
    assert {r.fields["sqlstate"] for r in logged} == {sqlstate}  # type: ignore[attr-defined]
    assert all(r.levelno == logging.ERROR for r in logged)
    assert "4.6533" not in repr([r.__dict__ for r in caplog.records])  # no content


async def test_persistent_data_error_does_not_stop_the_loop_for_other_partitions() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.reject_with("23505")
    client.queue_poll(0, point_message(1, 0))
    consumer = _consumer(client, history)
    await consumer.run_once()
    history.accept_again()
    client.queue_poll(1, point_message(2, 0))

    await consumer.run_once()

    assert client.commits == [{_tp(1): 1}]
    assert client.paused_now == {_tp(0)}


async def test_commit_failure_other_than_rebalance_is_logged_and_does_not_kill_the_loop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    client.commit_error = KafkaError()
    client.queue_poll(0, point_message(1, 0))
    caplog.set_level(logging.INFO)
    consumer = _consumer(client, history)

    await consumer.run_once()  # does not raise

    assert len(history.rows) == 1
    assert any(r.getMessage() == "commit_failed" for r in caplog.records)

    # The next batch commits an offset past the lost one, which covers it.
    client.commit_error = None
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    await consumer.run_once()
    assert client.commits == [{_tp(0): 2}]
