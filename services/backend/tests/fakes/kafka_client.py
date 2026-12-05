"""In-memory stand-in for the `AIOKafkaConsumer` surface used by `TelemetryConsumer`."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from aiokafka import TopicPartition
from aiokafka.errors import IllegalStateError

TOPIC = "telemetry.raw.v1"


@dataclass(frozen=True, slots=True)
class FakeRecord:
    topic: str
    partition: int
    offset: int
    value: bytes | None


class FakeKafkaClient:
    """Returns the queued polls in order, then empty polls; records commits and pauses."""

    def __init__(
        self, assigned: tuple[int, ...] = (0, 1, 2), *, deliver_paused: bool = False
    ) -> None:
        # `deliver_paused` models the race where records of a paused partition still come back.
        self._deliver_paused = deliver_paused
        self._delivered: list[FakeRecord] = []
        self._before_getmany: dict[int, Callable[[], None]] = {}
        self._after_getmany: dict[int, Callable[[], None]] = {}
        self.seek_error: Exception | None = None  # raised by `seek` (a race the fake cannot see)
        self.seeks: list[tuple[TopicPartition, int]] = []
        self._polls: list[dict[TopicPartition, list[FakeRecord]]] = []
        self._assigned = {TopicPartition(TOPIC, p) for p in assigned}
        self._paused: set[TopicPartition] = set()
        self.commits: list[dict[TopicPartition, int]] = []
        self.paused: list[TopicPartition] = []  # every partition ever passed to `pause`
        self.resumed: list[TopicPartition] = []
        self.getmany_calls = 0
        self.commit_error: Exception | None = None

    @property
    def paused_now(self) -> set[TopicPartition]:
        return set(self._paused)

    def queue_poll(self, partition: int, *values: bytes | None, first_offset: int = 0) -> None:
        tp = TopicPartition(TOPIC, partition)
        records = [
            FakeRecord(TOPIC, partition, first_offset + i, value) for i, value in enumerate(values)
        ]
        self._polls.append({tp: records})

    def queue_multi_poll(self, polls: dict[int, list[bytes | None]]) -> None:
        self._polls.append(
            {
                TopicPartition(TOPIC, partition): [
                    FakeRecord(TOPIC, partition, offset, value)
                    for offset, value in enumerate(values)
                ]
                for partition, values in polls.items()
            }
        )

    async def getmany(
        self, *partitions: Any, **kwargs: Any
    ) -> dict[TopicPartition, list[FakeRecord]]:
        """Like the real consumer: only assigned, unpaused partitions deliver records."""
        self.getmany_calls += 1
        action = self._before_getmany.pop(self.getmany_calls, None)
        if action is not None:
            action()
        delivered = self._next_visible_poll()
        action = self._after_getmany.pop(self.getmany_calls, None)
        if action is not None:
            action()
        return delivered

    def _next_visible_poll(self) -> dict[TopicPartition, list[FakeRecord]]:
        for index, poll in enumerate(self._polls):
            visible = {
                tp: records
                for tp, records in poll.items()
                if tp in self._assigned and (self._deliver_paused or tp not in self._paused)
            }
            if visible:
                del self._polls[index]
                for records in visible.values():
                    self._delivered.extend(records)
                return visible
        return {}

    def seek(self, partition: TopicPartition, offset: int) -> None:
        """Like the real consumer: the next read of the partition starts at `offset`.

        A partition that is not assigned (revoked by a rebalance) raises `IllegalStateError`.
        """
        if self.seek_error is not None:
            raise self.seek_error
        if partition not in self._assigned:
            raise IllegalStateError(f"No current assignment for partition {partition}")
        self.seeks.append((partition, offset))
        again = [
            r
            for r in self._delivered
            if (r.topic, r.partition) == (partition.topic, partition.partition)
            and r.offset >= offset
        ]
        if again:
            self._delivered = [r for r in self._delivered if r not in again]
            self._polls.insert(0, {partition: again})

    def run_before_getmany(self, call_number: int, action: Callable[[], None]) -> None:
        """Run `action` at the start of the n-th `getmany` call (e.g. a rebalance)."""
        self._before_getmany[call_number] = action

    def run_after_getmany(self, call_number: int, action: Callable[[], None]) -> None:
        """Run `action` right after the n-th `getmany` call returned (e.g. a rebalance)."""
        self._after_getmany[call_number] = action

    def assign(self, *partitions: int) -> None:
        """A rebalance gives these partitions to this member (fresh state: not paused)."""
        for partition in partitions:
            tp = TopicPartition(TOPIC, partition)
            self._assigned.add(tp)
            self._paused.discard(tp)

    def unassign(self, *partitions: int) -> None:
        for partition in partitions:
            tp = TopicPartition(TOPIC, partition)
            self._assigned.discard(tp)
            self._paused.discard(tp)

    async def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        if self.commit_error is not None:
            raise self.commit_error
        self.commits.append(dict(offsets))

    def pause(self, *partitions: TopicPartition) -> None:
        self.paused.extend(partitions)
        self._paused.update(partitions)

    def resume(self, *partitions: TopicPartition) -> None:
        self.resumed.extend(partitions)
        self._paused.difference_update(partitions)

    def assignment(self) -> set[TopicPartition]:
        return set(self._assigned)


@dataclass
class EventLog:
    """Shared ordering of what happened (persist before commit)."""

    events: list[str] = field(default_factory=list)
