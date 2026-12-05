"""TelemetryConsumer loop with fakes: duplicate, out-of-order and invalid messages."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from aiokafka import TopicPartition
from aiokafka.errors import CommitFailedError, IllegalStateError, KafkaError

from fleet.processor.application.ports import DeadLetter
from fleet.processor.domain.errors import (
    INVALID_STORED_STATE,
    STATE_NOT_WRITTEN,
    InconsistentTracking,
)
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.dead_letter_queue import InMemoryDeadLetterQueue
from tests.fakes.kafka_client import TOPIC, FakeKafkaClient
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import build_process_batch
from tests.support.telemetry_messages import message_without_vehicle_id, point_message

pytestmark = pytest.mark.unit

REMINDER_S = 60.0
DESERIALIZATION_STAGE = "deserialization"
CONFIG = ConsumerConfig(
    max_records=500,
    timeout_ms=200,
    retry_backoff=BackoffPolicy(base_s=0.001, max_s=0.002),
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
    dead_letters: InMemoryDeadLetterQueue | None = None,
    **config: Any,
) -> TelemetryConsumer:
    return TelemetryConsumer(
        client,
        build_process_batch(history),
        dead_letters or InMemoryDeadLetterQueue(),
        replace(CONFIG, monotonic=monotonic or FakeMonotonic(), **config),
        stop or asyncio.Event(),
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


async def test_invalid_message_goes_to_the_dlq_and_the_partition_keeps_going() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue()
    bad = message_without_vehicle_id(1, 1)
    client.queue_multi_poll(
        {0: [point_message(1, 0), bad, point_message(1, 2)], 1: [point_message(2, 0)]}
    )
    consumer = _consumer(client, history, dead_letters=dlq)

    await consumer.run_once()

    assert len(history.rows) == 3  # the valid ones on both sides of the bad one, and partition 1
    assert dlq.letters == [
        DeadLetter(
            value=bad,  # the original bytes, untouched
            stage=DESERIALIZATION_STAGE,
            reason=dlq.letters[0].reason,
            partition=0,
            offset=1,
        )
    ]
    assert "vehicle_id" in dlq.letters[0].reason
    assert client.commits == [{_tp(0): 3, _tp(1): 1}]  # past the bad message
    assert client.paused == []  # a bad message no longer holds a partition back
    assert consumer.paused_partitions() == []


async def test_invalid_message_first_in_its_partition_is_dead_lettered_and_committed() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue()
    client.queue_poll(0, message_without_vehicle_id(1, 0), point_message(1, 1))

    await _consumer(client, history, dead_letters=dlq).run_once()

    assert [(letter.partition, letter.offset) for letter in dlq.letters] == [(0, 0)]
    assert len(history.rows) == 1
    assert client.commits == [{_tp(0): 2}]


async def test_tombstone_is_dead_lettered_without_a_value() -> None:
    client = FakeKafkaClient()
    dlq = InMemoryDeadLetterQueue()
    client.queue_poll(0, None)

    await _consumer(client, InMemoryTelemetryHistory(), dead_letters=dlq).run_once()

    assert [letter.value for letter in dlq.letters] == [None]
    assert client.commits == [{_tp(0): 1}]


class CommitCountingQueue(InMemoryDeadLetterQueue):
    """Notes how many commits had happened each time it was asked to store a letter."""

    def __init__(self, client: FakeKafkaClient, failures: int = 0) -> None:
        super().__init__(failures)
        self._client = client
        self.commits_seen: list[int] = []

    async def send(self, letter: DeadLetter) -> None:
        self.commits_seen.append(len(self._client.commits))
        await super().send(letter)


async def test_offset_is_committed_only_after_the_dlq_confirmed() -> None:
    client = FakeKafkaClient()
    dlq = CommitCountingQueue(client, failures=2)
    client.queue_poll(0, message_without_vehicle_id(1, 0))

    await _consumer(client, InMemoryTelemetryHistory(), dead_letters=dlq).run_once()

    assert dlq.commits_seen == [0, 0, 0]  # two failed attempts and the one that worked
    assert len(dlq.letters) == 1  # delivered once it came back, not lost
    assert client.commits == [{_tp(0): 1}]  # a single commit, after the DLQ confirmed


async def test_stop_while_the_dlq_is_down_exits_without_committing() -> None:
    client = FakeKafkaClient()
    dlq = InMemoryDeadLetterQueue(failures=10**9)
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    stop = asyncio.Event()
    consumer = _consumer(client, InMemoryTelemetryHistory(), stop, dead_letters=dlq)

    task = asyncio.create_task(consumer.run())
    try:
        async with asyncio.timeout(5):
            while dlq.calls < 2:  # noqa: ASYNC110 - polls a counter of the fake
                await asyncio.sleep(0.001)
        stop.set()
        await asyncio.wait_for(task, 5)
    finally:
        task.cancel()

    assert client.commits == []
    assert not dlq.letters


async def test_dlq_outage_pauses_every_assigned_partition_and_keeps_polling() -> None:
    client = FakeKafkaClient(assigned=(0, 1, 2))
    paused_at_attempt: list[set[TopicPartition]] = []

    class Recording(InMemoryDeadLetterQueue):
        async def send(self, letter: DeadLetter) -> None:
            paused_at_attempt.append(client.paused_now)
            await super().send(letter)

    dlq = Recording(failures=3)
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    polls_before = client.getmany_calls

    await _consumer(client, InMemoryTelemetryHistory(), dead_letters=dlq).run_once()

    everything = {_tp(0), _tp(1), _tp(2)}
    assert len(paused_at_attempt) == 4  # three failures and the attempt that worked
    assert paused_at_attempt[0] == set()  # the first attempt runs before any outage
    assert paused_at_attempt[1:] == [everything] * 3
    assert client.getmany_calls - polls_before >= 1 + 3  # the poll plus one per retry wait
    assert client.paused_now == set()  # resumed on recovery
    assert client.commits == [{_tp(0): 1}]


async def test_records_of_a_partition_assigned_during_a_dlq_outage_are_kept_for_recovery() -> None:
    """AUD-012: a rebalance during the DLQ wait must not make the loop skip what it brings."""
    client = FakeKafkaClient(assigned=(0,))
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue(failures=3)
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    client.queue_poll(5, point_message(5, 0), point_message(5, 1))
    client.run_before_getmany(3, lambda: client.assign(5))  # 1: poll, 2: first wait, 3: second
    consumer = _consumer(client, history, dead_letters=dlq)

    await consumer.run_once()
    assert client.commits == [{_tp(0): 1}]  # nothing of partition 5 stored or committed yet
    assert not history.rows
    assert _tp(5) not in client.paused_now  # resumed on recovery

    await consumer.run_once()

    assert len(history.rows) == 2
    assert client.commits == [{_tp(0): 1}, {_tp(5): 2}]


async def test_records_returned_during_a_dlq_outage_are_not_skipped() -> None:
    client = FakeKafkaClient(assigned=(0,), deliver_paused=True)
    history = InMemoryTelemetryHistory()
    dlq = InMemoryDeadLetterQueue(failures=2)
    client.queue_poll(0, message_without_vehicle_id(1, 0))
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    consumer = _consumer(client, history, dead_letters=dlq)

    await consumer.run_once()
    await consumer.run_once()

    assert (_tp(0), 1) in client.seeks
    assert len(history.rows) == 1
    assert client.commits == [{_tp(0): 1}, {_tp(0): 2}]


async def test_partition_revoked_before_the_rewind_is_skipped_without_crashing() -> None:
    """N4: the group takes the partition away between the read and the seek."""
    client = FakeKafkaClient(assigned=(0, 1), deliver_paused=True)
    history = InMemoryTelemetryHistory(failures=1)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(1, point_message(2, 0))
    # The wait after the failed attempt reads partition 1's records and then loses the partition.
    client.run_after_getmany(2, lambda: client.unassign(1))
    consumer = _consumer(client, history)

    await consumer.run_once()  # does not raise

    assert all(partition != _tp(1) for partition, _ in client.seeks)
    assert client.commits == [{_tp(0): 1}]


async def test_a_seek_refused_during_the_rewind_is_logged_and_the_loop_survives(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKafkaClient(assigned=(0,), deliver_paused=True)
    history = InMemoryTelemetryHistory(failures=1)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    client.seek_error = IllegalStateError("revoked in the meantime")
    caplog.set_level(logging.INFO)

    await _consumer(client, history).run_once()  # does not raise

    skipped = [r for r in caplog.records if r.getMessage() == "rewind_skipped_after_rebalance"]
    assert skipped
    assert skipped[0].levelno == logging.WARNING
    assert client.commits == [{_tp(0): 1}]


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


async def test_recovery_does_not_resume_a_partition_paused_for_a_rejected_batch() -> None:
    client = FakeKafkaClient(assigned=(0, 1))
    history = InMemoryTelemetryHistory()
    history.reject_with("23505")
    client.queue_poll(0, point_message(1, 0))
    consumer = _consumer(client, history)
    await consumer.run_once()
    history.accept_again()
    history.fail_next(2)
    client.queue_poll(1, point_message(2, 0))

    await consumer.run_once()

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


async def _paused_by_a_rejected_batch(
    client: FakeKafkaClient, consumer: TelemetryConsumer, history: InMemoryTelemetryHistory
) -> None:
    history.reject_with("23505")
    client.queue_poll(0, point_message(1, 0))
    await consumer.run_once()


async def test_partition_lost_in_a_rebalance_is_no_longer_reported_as_paused() -> None:
    client = FakeKafkaClient(assigned=(0, 1))
    history = InMemoryTelemetryHistory()
    consumer = _consumer(client, history)
    await _paused_by_a_rejected_batch(client, consumer, history)
    assert consumer.paused_partitions() == [f"{TOPIC}:0"]

    client.unassign(0)
    await consumer.run_once()

    assert consumer.paused_partitions() == []


async def test_paused_partition_is_reported_again_periodically_at_error_level(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKafkaClient()
    clock = FakeMonotonic()
    history = InMemoryTelemetryHistory()
    consumer = _consumer(client, history, monotonic=clock)
    await _paused_by_a_rejected_batch(client, consumer, history)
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


# M9: a conflict of the state is retried a bounded number of times -------------------------------

CONFLICT_RETRIES = 5


async def test_a_conflict_of_the_state_is_retried_and_the_batch_goes_through() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.conflict_next(2)  # a race that resolves by itself
    client.queue_poll(0, point_message(1, 0))

    consumer = _consumer(client, history, conflict_retries=CONFLICT_RETRIES)
    await consumer.run_once()

    assert history.calls == 3
    assert len(history.rows) == 1
    assert client.commits == [{_tp(0): 1}]
    assert consumer.paused_partitions() == []
    assert client.paused_now == set()


async def test_a_conflict_that_never_resolves_pauses_the_partition_after_the_retries(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.conflict_next(10**9)
    client.queue_poll(0, point_message(1, 0))
    caplog.set_level(logging.INFO)
    consumer = _consumer(client, history, conflict_retries=CONFLICT_RETRIES)

    await consumer.run_once()  # does not raise

    assert history.calls == 1 + CONFLICT_RETRIES  # the first attempt and the retries, no more
    assert client.commits == []
    assert client.paused_now == {_tp(0)}
    assert consumer.paused_partitions() == [f"{TOPIC}:0"]
    [rejected] = [r for r in caplog.records if r.getMessage() == "batch_rejected_by_database"]
    assert rejected.fields["sqlstate"] == "23505"  # type: ignore[attr-defined]


async def test_other_class_23_errors_are_still_paused_at_once() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.reject_with("23502")
    client.queue_poll(0, point_message(1, 0))

    await _consumer(client, history, conflict_retries=CONFLICT_RETRIES).run_once()

    assert history.calls == 1  # not retried
    assert client.paused_now == {_tp(0)}


async def test_a_conflict_retry_pauses_every_partition_and_keeps_polling() -> None:
    client = FakeKafkaClient(assigned=(0, 1, 2))
    history = PausedStateRecordingHistory(client, failures=0)
    history.conflict_next(2)
    client.queue_poll(0, point_message(1, 0))
    polls_before = client.getmany_calls

    await _consumer(client, history, conflict_retries=CONFLICT_RETRIES).run_once()

    everything = {_tp(0), _tp(1), _tp(2)}
    assert history.paused_at_call[0] == set()
    assert history.paused_at_call[1:] == [everything] * 2
    assert client.getmany_calls - polls_before >= 1 + 2  # the poll plus one per retry wait
    assert client.paused_now == set()  # resumed on recovery


async def test_records_of_a_partition_assigned_during_a_conflict_retry_are_kept() -> None:
    """AUD-012: a rebalance in the wait between conflict retries must not make the loop skip
    what it brings."""
    client = FakeKafkaClient(assigned=(0,))
    history = InMemoryTelemetryHistory()
    history.conflict_next(3)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(5, point_message(5, 0), point_message(5, 1))
    client.run_before_getmany(3, lambda: client.assign(5))  # 1: poll, 2: first wait, 3: second
    consumer = _consumer(client, history, conflict_retries=CONFLICT_RETRIES)

    await consumer.run_once()
    assert client.commits == [{_tp(0): 1}]  # nothing of partition 5 stored or committed yet
    assert len(history.rows) == 1
    assert _tp(5) not in client.paused_now  # resumed on recovery

    await consumer.run_once()

    assert len(history.rows) == 3
    assert client.commits == [{_tp(0): 1}, {_tp(5): 2}]


async def test_records_returned_during_a_conflict_retry_are_not_skipped() -> None:
    client = FakeKafkaClient(assigned=(0,), deliver_paused=True)
    history = InMemoryTelemetryHistory()
    history.conflict_next(2)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    consumer = _consumer(client, history, conflict_retries=CONFLICT_RETRIES)

    await consumer.run_once()
    await consumer.run_once()

    assert (_tp(0), 1) in client.seeks  # the position was put back before the lost records
    assert len(history.rows) == 2
    assert client.commits == [{_tp(0): 1}, {_tp(0): 2}]


async def test_partition_revoked_during_a_conflict_retry_is_not_seeked_nor_resumed() -> None:
    client = FakeKafkaClient(assigned=(0, 1), deliver_paused=True)
    history = InMemoryTelemetryHistory()
    history.conflict_next(1)
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(1, point_message(2, 0))
    client.run_after_getmany(2, lambda: client.unassign(1))  # lost while the wait read it
    consumer = _consumer(client, history, conflict_retries=CONFLICT_RETRIES)

    await consumer.run_once()  # does not raise

    assert all(partition != _tp(1) for partition, _ in client.seeks)
    assert _tp(1) not in client.resumed
    assert client.commits == [{_tp(0): 1}]


async def test_stop_during_a_conflict_retry_exits_without_committing() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.conflict_next(10**9)
    client.queue_poll(0, point_message(1, 0))
    stop = asyncio.Event()
    consumer = _consumer(
        client,
        history,
        stop,
        conflict_retries=10**6,
        retry_backoff=BackoffPolicy(base_s=0.001, max_s=0.002),
    )

    task = asyncio.create_task(consumer.run())
    async with asyncio.timeout(5):
        while history.calls < 2:  # noqa: ASYNC110 - polls a counter of the fake
            await asyncio.sleep(0.001)
    stop.set()
    await asyncio.wait_for(task, 5)

    assert client.commits == []


# M19: the relay is woken once the batch is stored ---------------------------------------------


class CountingSignal:
    def __init__(self) -> None:
        self.calls = 0
        self.commits_seen: list[int] = []

    def __call__(self) -> None:
        self.calls += 1


async def test_the_relay_is_woken_once_per_stored_batch() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    signal = CountingSignal()
    client.queue_poll(0, point_message(1, 0))
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    consumer = _consumer(client, history, on_batch_stored=signal)

    await consumer.run_once()
    assert signal.calls == 1
    await consumer.run_once()

    assert signal.calls == 2


async def test_the_relay_is_not_woken_when_nothing_was_stored() -> None:
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    signal = CountingSignal()
    client.queue_poll(0, message_without_vehicle_id(1, 0))  # only a dead letter
    consumer = _consumer(client, history, on_batch_stored=signal)
    await consumer.run_once()  # an empty poll follows
    await consumer.run_once()

    history.reject_with("23502")
    client.queue_poll(0, point_message(1, 1), first_offset=1)
    await consumer.run_once()  # a rejected batch stores nothing

    assert signal.calls == 0


async def test_the_relay_is_woken_even_if_the_commit_is_lost_to_a_rebalance() -> None:
    """AUD-012: the batch is in the database even when the group took the partition away, and
    the events it registered are waiting in the outbox."""
    client = FakeKafkaClient(assigned=(0, 1))
    history = InMemoryTelemetryHistory(failures=2)
    client.commit_error = CommitFailedError()
    client.queue_poll(0, point_message(1, 0))
    client.run_after_getmany(2, lambda: client.unassign(0))  # lost during the first retry wait
    signal = CountingSignal()

    await _consumer(client, history, on_batch_stored=signal).run_once()  # does not raise

    assert len(history.rows) == 1
    assert client.commits == []  # the commit was refused
    assert signal.calls == 1


async def test_the_relay_is_woken_after_the_database_not_before() -> None:
    client = FakeKafkaClient()
    signal = CountingSignal()
    rows_when_woken: list[int] = []
    history = InMemoryTelemetryHistory()

    def wake() -> None:
        rows_when_woken.append(len(history.rows))
        signal()

    client.queue_poll(0, point_message(1, 0))

    await _consumer(client, history, on_batch_stored=wake).run_once()

    assert rows_when_woken == [1]


@pytest.mark.parametrize("stand_in", [INVALID_STORED_STATE, STATE_NOT_WRITTEN])
async def test_a_store_rejection_without_a_sqlstate_pauses_the_partition_like_any_other(
    stand_in: str, caplog: pytest.LogCaptureFixture
) -> None:
    """An invalid stored state or a write the guard dropped is data, not a bug of this cycle."""
    client = FakeKafkaClient()
    history = InMemoryTelemetryHistory()
    history.reject_with(stand_in)
    client.queue_poll(0, point_message(1, 0))
    caplog.set_level(logging.INFO)
    consumer = _consumer(client, history)

    await consumer.run_once()  # does not raise

    assert client.commits == []
    assert client.paused_now == {_tp(0)}
    [logged] = [r for r in caplog.records if r.getMessage() == "batch_rejected_by_database"]
    assert logged.fields["sqlstate"] == stand_in  # type: ignore[attr-defined]


@pytest.mark.parametrize("stand_in", [INVALID_STORED_STATE, STATE_NOT_WRITTEN])
async def test_a_partition_held_for_a_store_rejection_and_lost_in_a_rebalance_is_released(
    stand_in: str,
) -> None:
    """AUD-012: the pause of this rejection follows the assignment like every other pause."""
    client = FakeKafkaClient(assigned=(0, 1))
    history = InMemoryTelemetryHistory()
    history.reject_with(stand_in)
    client.queue_poll(0, point_message(1, 0))
    consumer = _consumer(client, history)
    await consumer.run_once()
    assert consumer.paused_partitions() == [f"{TOPIC}:0"]

    client.unassign(0)
    await consumer.run_once()

    assert consumer.paused_partitions() == []
    assert _tp(0) not in client.resumed  # not ours to resume any more


async def test_an_inconsistency_of_the_domain_is_a_bug_and_is_not_swallowed_by_the_consumer() -> (
    None
):
    class Inconsistent(InMemoryTelemetryHistory):
        async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
            raise InconsistentTracking("a rule of the domain was broken")

    client = FakeKafkaClient()
    client.queue_poll(0, point_message(1, 0))

    with pytest.raises(InconsistentTracking):
        await _consumer(client, Inconsistent()).run_once()

    assert client.commits == []
    assert client.paused_now == set()
