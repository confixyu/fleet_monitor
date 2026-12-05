"""Kafka consumer loop of the processor (design decision 6, stream-processing.md section 2).

Delivery is at-least-once with an exactly-once effect in the data: offsets are committed only
after the batch is persisted, and the history ignores points it already has.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from aiokafka import TopicPartition
from aiokafka.errors import CommitFailedError, KafkaError

from fleet.processor.application.use_cases.process_telemetry_batch import (
    BatchSummary,
    ProcessTelemetryBatch,
)
from fleet.processor.domain.errors import HistoryRejected, HistoryUnavailable
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.interfaces.kafka.deserializer import ContractViolation, deserialize_point
from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy, retry_with_backoff

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000


class Record(Protocol):
    """The part of a Kafka record the consumer reads."""

    topic: str
    partition: int
    offset: int
    value: bytes | None


class KafkaClient(Protocol):
    """The part of `AIOKafkaConsumer` the loop uses (the real consumer satisfies it)."""

    async def getmany(
        self, *partitions: Any, timeout_ms: int = 0, max_records: int | None = None
    ) -> Mapping[TopicPartition, Sequence[Record]]: ...

    async def commit(self, offsets: Mapping[TopicPartition, int]) -> None: ...

    def pause(self, *partitions: TopicPartition) -> None: ...

    def resume(self, *partitions: TopicPartition) -> None: ...

    def assignment(self) -> set[TopicPartition]: ...

    def seek(self, partition: TopicPartition, offset: int) -> None: ...


@dataclass(frozen=True, slots=True)
class ConsumerConfig:
    max_records: int
    timeout_ms: int
    db_backoff: BackoffPolicy
    paused_reminder_s: float  # how often a still-paused partition is logged again


class _Stopping(Exception):  # noqa: N818 - control flow, not an error
    """Shutdown was requested while the database was still failing: nothing to commit."""


@dataclass(slots=True)
class _Decoded:
    """What one poll turned into: points to persist, offsets safe to commit, partitions to pause."""

    points: list[TelemetryPoint]
    commit: dict[TopicPartition, int]
    invalid: dict[TopicPartition, tuple[int, str]]
    first_offsets: dict[TopicPartition, int]


class TelemetryConsumer:
    def __init__(
        self,
        client: KafkaClient,
        process_batch: ProcessTelemetryBatch,
        config: ConsumerConfig,
        stop: asyncio.Event,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._process_batch = process_batch
        self._config = config
        self._stop = stop
        self._monotonic = monotonic
        # Held back for good (until an operator acts): visible in /health and in periodic logs.
        self._paused: set[TopicPartition] = set()
        self._last_reminder = monotonic()
        # Paused only while the database is down; resumed on recovery.
        self._outage_paused: set[TopicPartition] = set()

    def paused_partitions(self) -> list[str]:
        """The partitions held back by a bad message or a rejected batch, as `topic:partition`."""
        return sorted(f"{tp.topic}:{tp.partition}" for tp in self._paused)

    async def run(self) -> None:
        """Consume until `stop` is set. A batch in progress is finished and committed first."""
        try:
            while not self._stop.is_set():
                await self.run_once()
        except _Stopping:
            log_event(logger, "consumer_stopped_before_commit", level=logging.WARNING)

    async def run_once(self) -> None:
        self._forget_unassigned()
        polled = await self._client.getmany(
            timeout_ms=self._config.timeout_ms, max_records=self._config.max_records
        )
        self._remind_if_paused()
        if not polled:
            return
        decoded = self._decode(polled)
        self._pause_invalid(decoded.invalid)
        try:
            if decoded.points:
                await self._persist(decoded.points)
        except HistoryRejected as rejected:
            # The batch is lost to this process until someone looks at it: nothing is committed.
            self._pause_rejected(decoded, rejected.sqlstate)
            return
        await self._commit(decoded.commit)

    def _decode(self, polled: Mapping[TopicPartition, Sequence[Record]]) -> _Decoded:
        decoded = _Decoded(points=[], commit={}, invalid={}, first_offsets={})
        for partition, records in polled.items():
            for record in records:
                decoded.first_offsets.setdefault(partition, record.offset)
                try:
                    decoded.points.append(deserialize_point(record.value))
                except ContractViolation as violation:
                    # Everything before the bad record is fine; nothing after it may be committed.
                    decoded.invalid[partition] = (record.offset, violation.reason)
                    break
                decoded.commit[partition] = record.offset + 1
        return decoded

    def _pause_invalid(self, invalid: Mapping[TopicPartition, tuple[int, str]]) -> None:
        for partition, (offset, reason) in invalid.items():
            # Never the content of the message: it may carry coordinates (D5).
            log_event(
                logger,
                "message_contract_violation",
                level=logging.ERROR,
                topic=partition.topic,
                partition=partition.partition,
                offset=offset,
                reason=reason,
            )
            self._pause(partition)

    def _pause_rejected(self, decoded: _Decoded, sqlstate: str) -> None:
        for partition in decoded.commit:
            # Partition, first offset of the batch and SQLSTATE; never the content (D5).
            log_event(
                logger,
                "batch_rejected_by_database",
                level=logging.ERROR,
                topic=partition.topic,
                partition=partition.partition,
                offset=decoded.first_offsets[partition],
                sqlstate=sqlstate,
            )
            self._pause(partition)

    def _pause(self, partition: TopicPartition) -> None:
        if not self._paused:
            self._last_reminder = self._monotonic()
        self._paused.add(partition)
        self._client.pause(partition)

    def _remind_if_paused(self) -> None:
        """Nobody may forget a paused partition: Kafka retention deletes what waits behind it."""
        if not self._paused:
            return
        now = self._monotonic()
        if now - self._last_reminder < self._config.paused_reminder_s:
            return
        self._last_reminder = now
        log_event(
            logger,
            "partitions_still_paused",
            level=logging.ERROR,
            partitions=self.paused_partitions(),
        )

    async def _persist(self, points: list[TelemetryPoint]) -> BatchSummary:
        started = time.perf_counter()
        try:
            summary = await retry_with_backoff(
                lambda: self._process_batch.execute(points),
                retryable=(HistoryUnavailable,),
                policy=self._config.db_backoff,
                sleep=self._wait_for_database,
            )
        finally:
            self._resume_after_outage()
        log_event(
            logger,
            "batch_processed",
            points=len(points),
            inserted=summary.inserted,
            duplicates=summary.duplicates,
            duration_ms=round((time.perf_counter() - started) * MS_PER_SECOND, 1),
        )
        return summary

    async def _wait_for_database(self, delay_s: float) -> None:
        """Wait out a retry delay without leaving the consumer group.

        Every assigned partition is paused and `getmany` keeps being called (it returns nothing):
        that counts as polling, so the group does not evict this consumer however long the
        database stays down (`max_poll_interval_ms`). A rebalance creates fresh, unpaused
        partition states, so the pause is repeated before every `getmany`; if records come back
        anyway, the position is put back so none of them is skipped.
        """
        log_event(logger, "history_unavailable_retrying", level=logging.WARNING, delay_s=delay_s)
        keepalive_s = max(self._config.timeout_ms, 1) / MS_PER_SECOND
        remaining_s = delay_s
        while remaining_s > 0:
            self._forget_unassigned()
            self._pause_for_outage()
            returned = await self._client.getmany(timeout_ms=0)
            self._rewind(returned)
            slice_s = min(remaining_s, keepalive_s)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=slice_s)
            except TimeoutError:
                remaining_s -= slice_s
                continue
            raise _Stopping

    def _forget_unassigned(self) -> None:
        """Drop partitions lost in a rebalance: they are not ours to report or resume.

        One paused for a bad message and assigned again is read from the committed offset and
        paused again, which is correct.
        """
        assigned = self._client.assignment()
        self._paused &= assigned
        self._outage_paused &= assigned

    def _pause_for_outage(self) -> None:
        targets = [
            tp
            for tp in self._client.assignment()
            if tp not in self._paused and tp not in self._outage_paused
        ]
        if targets:
            self._client.pause(*targets)
            self._outage_paused.update(targets)

    def _rewind(self, returned: Mapping[TopicPartition, Sequence[Record]]) -> None:
        """Undo a read made while the database is down: those records must be processed later."""
        for partition, records in returned.items():
            if records:
                self._client.seek(partition, records[0].offset)

    def _resume_after_outage(self) -> None:
        if not self._outage_paused:
            return
        assigned = self._client.assignment()
        # A partition lost in a rebalance is not ours to resume; one paused for good stays so.
        resumable = [tp for tp in self._outage_paused if tp in assigned and tp not in self._paused]
        self._outage_paused = set()
        if resumable:
            self._client.resume(*resumable)
            log_event(logger, "history_available_again", partitions=len(resumable))

    async def _commit(self, offsets: dict[TopicPartition, int]) -> None:
        if not offsets:
            return
        try:
            await self._client.commit(offsets)
        except CommitFailedError:
            # The group rebalanced: the partitions belong to someone else now, and whoever
            # reads them again finds the data already stored (idempotent history).
            log_event(logger, "commit_skipped_after_rebalance", level=logging.WARNING)
        except KafkaError as exc:
            # Nothing is lost: the next batch commits a later offset, which covers this one, and
            # if the process dies first the batch is read again and the history absorbs it.
            log_event(logger, "commit_failed", level=logging.WARNING, error=type(exc).__name__)
