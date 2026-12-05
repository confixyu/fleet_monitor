"""In-memory stand-in for the `AIOKafkaConsumer` surface used by `FeedConsumer`.

It has no `commit`: the feed never commits, so calling it would raise `AttributeError`.
"""

import asyncio
from dataclasses import dataclass
from typing import Any

from aiokafka import TopicPartition

STATE_TOPIC = "vehicle.state-changed.v1"
ALERT_TOPIC = "alerts.v1"


@dataclass(frozen=True, slots=True)
class FakeFeedRecord:
    topic: str
    partition: int
    offset: int
    value: bytes | None


class FakeFeedClient:
    def __init__(self) -> None:
        self._polls: list[list[FakeFeedRecord]] = []
        self._errors: list[Exception] = []
        self.getmany_calls = 0
        self._offset = 0

    def queue(self, topic: str, *values: bytes | None) -> None:
        records = []
        for value in values:
            records.append(FakeFeedRecord(topic, 0, self._offset, value))
            self._offset += 1
        self._polls.append(records)

    def fail_next_poll(self, error: Exception) -> None:
        self._errors.append(error)

    async def getmany(self, *partitions: Any, **kwargs: Any) -> dict[TopicPartition, list[Any]]:
        self.getmany_calls += 1
        await asyncio.sleep(0.001)  # like the real consumer, a poll always lets the loop run
        if self._errors:
            raise self._errors.pop(0)
        if not self._polls:
            return {}
        records = self._polls.pop(0)
        return {TopicPartition(records[0].topic, 0): records}

    def assignment(self) -> set[TopicPartition]:
        return {TopicPartition(STATE_TOPIC, 0), TopicPartition(ALERT_TOPIC, 0)}

    async def position(self, partition: TopicPartition) -> int:
        return 0
