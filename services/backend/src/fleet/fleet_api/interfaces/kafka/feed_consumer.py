"""Kafka consumer that feeds the live feed (design decision 3 of `operator-dashboard`).

Each instance reads with its own group, from the latest offset, and never commits: the feed is an
ephemeral projection, and what was missed while the process was down is covered by the `snapshot`
read from the database when a client connects. So there is no offset to protect, no dead-letter
queue and no pause: a message that breaks its contract is logged and skipped.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from aiokafka import TopicPartition
from aiokafka.errors import KafkaError

from fleet.fleet_api.application.ports import FeedSink
from fleet.fleet_api.interfaces.kafka.feed_messages import (
    ContractViolation,
    parse_alert,
    parse_state_changed,
)
from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy, backoff_delay

logger = logging.getLogger(__name__)

STATE_KIND = "state"
ALERT_KIND = "alert"


class Record(Protocol):
    """The part of a Kafka record the consumer reads."""

    topic: str
    partition: int
    offset: int
    value: bytes | None


class KafkaClient(Protocol):
    """The part of `AIOKafkaConsumer` the loop uses (the real consumer satisfies it).

    There is no `commit` on purpose.
    """

    async def getmany(
        self, *partitions: Any, timeout_ms: int = 0, max_records: int | None = None
    ) -> Mapping[TopicPartition, Sequence[Record]]: ...

    def assignment(self) -> set[TopicPartition]: ...

    async def position(self, partition: TopicPartition) -> int: ...


@dataclass(frozen=True, slots=True)
class FeedConsumerConfig:
    max_records: int
    timeout_ms: int
    retry_backoff: BackoffPolicy  # waits while the broker is unreachable


class FeedConsumer:
    def __init__(
        self,
        client: KafkaClient,
        feed: FeedSink,
        topics: Mapping[str, str],
        config: FeedConsumerConfig,
        stop: asyncio.Event,
    ) -> None:
        """`topics` maps a topic name to its kind: `STATE_KIND` or `ALERT_KIND`."""
        self._client = client
        self._feed = feed
        self._topics = topics
        self._config = config
        self._stop = stop
        self._running = False

    def is_running(self) -> bool:
        return self._running

    async def pin_to_latest(self) -> None:
        """Resolve the starting position now, so every message published afterwards is read.

        With `auto_offset_reset=latest` the position is resolved lazily at the first fetch: a
        message published between `start()` and that fetch would be lost.
        """
        for partition in self._client.assignment():
            await self._client.position(partition)

    async def run(self) -> None:
        self._running = True
        failures = 0
        try:
            while not self._stop.is_set():
                try:
                    polled = await self._client.getmany(
                        timeout_ms=self._config.timeout_ms, max_records=self._config.max_records
                    )
                except KafkaError as exc:
                    failures += 1
                    log_event(
                        logger,
                        "feed_poll_failed",
                        level=logging.ERROR,
                        error_type=type(exc).__name__,
                    )
                    await self._wait(backoff_delay(self._config.retry_backoff, failures))
                    continue
                failures = 0
                for records in polled.values():
                    for record in records:
                        self._apply(record)
        finally:
            self._running = False

    async def _wait(self, delay_s: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), delay_s)
        except TimeoutError:
            return

    def _apply(self, record: Record) -> None:
        kind = self._topics.get(record.topic)
        if kind is None:
            return
        try:
            if kind == STATE_KIND:
                event_id, view = parse_state_changed(record.value)
                self._feed.vehicle_changed(event_id, view)
            else:
                alert_id, alert = parse_alert(record.value)
                self._feed.alert_raised(alert_id, alert)
        except ContractViolation as exc:
            # Topic and position only: the content may carry coordinates (D5).
            log_event(
                logger,
                "feed_message_invalid",
                level=logging.WARNING,
                topic=record.topic,
                partition=record.partition,
                offset=record.offset,
                reason=exc.reason,
            )
