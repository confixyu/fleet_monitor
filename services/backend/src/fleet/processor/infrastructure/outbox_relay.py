"""Publishes the outbox to Kafka, at least once and in order (design decisions 6 and 9).

Only one relay publishes at a time (a Postgres advisory lock), so the order in which events were
registered (`seq`) is the order in which they reach the topic, and with the vehicle as key that is
the per-vehicle order. A row is marked published only after the broker confirmed it: a crash or a
failure in between leaves it pending and it goes out again, with the same `event_id`.

A batch is settled in `seq` order. The rows before the first transient failure are marked and the
rest stays pending, so the retry resumes from the failed row. A row the broker refuses for good
(too large) is quarantined instead of retried, so it cannot block the queue.

Scheduling (when to publish, when to purge, how to wait after a failure) is not here: it belongs
to `interfaces/scheduler/outbox_loop.py`.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import asyncpg
from aiokafka import AIOKafkaProducer
from aiokafka.errors import (
    KafkaError,
    MessageSizeTooLargeError,
    RecordTooLargeError,
)

from fleet.processor.domain.errors import DomainError
from fleet.processor.infrastructure.postgres_errors import (
    DatabaseConnection,
    translate_database_errors,
)
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)

# Session-level advisory lock that keeps a single relay active. The sweeper uses another key.
# It is released explicitly when a pass ends. If that never runs (the task is cancelled in the
# middle of a statement, the connection breaks), asyncpg resets the session when the connection
# goes back to the pool and that drops every advisory lock of the session; a connection it cannot
# reset is closed, which also ends the session. Both are covered by tests (m25).
OUTBOX_RELAY_ADVISORY_LOCK_KEY = 7_310_002

# Errors that say something about the message and not about the state of the broker: the same row
# fails the same way however often it is sent. Anything else (timeouts, connection, leadership)
# is transient. `InvalidTopicError` is deliberately not here: the topic name comes from the
# configuration, not from the row, so a missing topic fails every row and heals when someone
# creates it. It blocks the queue (and counts in `/health`) instead of quarantining all of it.
_PERMANENT_ERRORS = (MessageSizeTooLargeError, RecordTooLargeError)

# Quarantined rows (`failed_at` set) are left out; the partial index covers exactly this filter.
_PENDING = """
SELECT seq, topic, partition_key, payload::text AS payload, now() - created_at AS age
FROM fleet.outbox
WHERE published_at IS NULL AND failed_at IS NULL
ORDER BY seq
LIMIT $1
"""
_MARK_PUBLISHED = "UPDATE fleet.outbox SET published_at = now() WHERE seq = ANY($1::bigint[])"
_QUARANTINE = "UPDATE fleet.outbox SET failed_at = now(), last_error = $2 WHERE seq = $1"
# Filters and orders by `published_at`, which is what the partial index `outbox_published_idx`
# (migration 0004) holds: the purge reads only published rows, oldest first, and the `LIMIT`
# bounds the statement (M8). Pending and quarantined rows are not in the index and the explicit
# `failed_at IS NULL` keeps it that way even if a row ever carried both marks.
PURGE_PUBLISHED_SQL = """
DELETE FROM fleet.outbox
WHERE seq IN (
    SELECT seq FROM fleet.outbox
    WHERE published_at IS NOT NULL
      AND published_at < now() - $1::interval
      AND failed_at IS NULL
    ORDER BY published_at
    LIMIT $2
)
"""
_COUNT_QUARANTINED = "SELECT count(*) FROM fleet.outbox WHERE failed_at IS NOT NULL"


class OutboxPublishFailed(DomainError):  # noqa: N818 - reads better as a state than an error
    """Kafka did not confirm part of the batch (timeout or broker error); rows stay pending."""


@dataclass(frozen=True, slots=True)
class OutboxRelayConfig:
    batch_size: int  # `OUTBOX_BATCH`
    publish_timeout_s: float  # wait for the broker to confirm one batch
    query_timeout_s: float
    retention: timedelta  # `OUTBOX_RETENTION_HOURS`
    stale_after: timedelta  # pending for longer than this is logged as an error
    purge_batch: int  # `OUTBOX_PURGE_BATCH`: rows one `DELETE` removes
    purge_max_rows: int  # `OUTBOX_PURGE_MAX_ROWS`: rows one call of `purge_published` removes


@dataclass(frozen=True, slots=True)
class _Settled:
    """What a batch came to, in `seq` order: rows to mark, rows to quarantine, first transient."""

    published: list[int]
    quarantined: list[tuple[int, str]]
    blocked_by: BaseException | None


class OutboxRelay:
    def __init__(
        self, pool: asyncpg.Pool, producer: AIOKafkaProducer, config: OutboxRelayConfig
    ) -> None:
        self._pool = pool
        self._producer = producer
        self._config = config

    async def publish_pending(self) -> int:
        """Publish everything pending, batch by batch, and return how many rows went out.

        Returns 0 without publishing when another relay holds the lock. Raises
        `OutboxPublishFailed` when Kafka does not confirm a row; the rows before it are marked,
        that one and the rest stay pending.
        """
        timeout = self._config.query_timeout_s
        with translate_database_errors():
            async with self._pool.acquire(timeout=timeout) as connection:
                locked = await connection.fetchval(
                    "SELECT pg_try_advisory_lock($1)",
                    OUTBOX_RELAY_ADVISORY_LOCK_KEY,
                    timeout=timeout,
                )
                if not locked:
                    return 0
                try:
                    return await self._drain(connection)
                finally:
                    await connection.execute(
                        "SELECT pg_advisory_unlock($1)",
                        OUTBOX_RELAY_ADVISORY_LOCK_KEY,
                        timeout=timeout,
                    )

    async def purge_published(self) -> int:
        """Delete the rows published more than the retention ago, in batches; return how many.

        Stops at `purge_max_rows` and leaves the rest for the next call, so a pass is always
        short. Pending and quarantined rows are never touched.
        """
        timeout = self._config.query_timeout_s
        purged = 0
        with translate_database_errors():
            async with self._pool.acquire(timeout=timeout) as connection:
                while purged < self._config.purge_max_rows:
                    limit = min(self._config.purge_batch, self._config.purge_max_rows - purged)
                    status: str = await connection.execute(
                        PURGE_PUBLISHED_SQL, self._config.retention, limit, timeout=timeout
                    )
                    deleted = int(status.rsplit(" ", 1)[-1])  # the command tag, "DELETE 3"
                    purged += deleted
                    if deleted < limit:
                        break
        return purged

    async def count_quarantined(self) -> int:
        """How many rows the broker refused for good and wait for a person (`/health`)."""
        timeout = self._config.query_timeout_s
        with translate_database_errors():
            async with self._pool.acquire(timeout=timeout) as connection:
                return int(await connection.fetchval(_COUNT_QUARANTINED, timeout=timeout))

    async def _drain(self, connection: DatabaseConnection) -> int:
        published = 0
        batch_size = self._config.batch_size
        while True:
            batch = await connection.fetch(
                _PENDING, batch_size, timeout=self._config.query_timeout_s
            )
            if not batch:
                return published
            self._alarm_if_stale(batch[0]["age"], len(batch))
            settled = _settle(batch, await self._publish(batch))
            await self._record(connection, batch, settled)
            published += len(settled.published)
            if settled.blocked_by is not None:
                self._log_failure(settled, len(batch), settled.blocked_by)
                raise OutboxPublishFailed("event bus did not confirm the batch") from (
                    settled.blocked_by
                )
            if len(batch) < batch_size:
                return published

    async def _record(
        self, connection: DatabaseConnection, batch: Sequence[asyncpg.Record], settled: _Settled
    ) -> None:
        timeout = self._config.query_timeout_s
        if settled.published:
            await connection.execute(_MARK_PUBLISHED, settled.published, timeout=timeout)
        if settled.quarantined:
            await connection.executemany(_QUARANTINE, settled.quarantined, timeout=timeout)
            topics = {row["seq"]: row["topic"] for row in batch}
            for seq, error_type in settled.quarantined:
                # Never the payload: it may hold coordinates and a plate.
                log_event(
                    logger,
                    "outbox_row_quarantined",
                    level=logging.ERROR,
                    seq=seq,
                    topic=topics[seq],
                    error_type=error_type,
                )

    def _alarm_if_stale(self, oldest_age: timedelta, batch_rows: int) -> None:
        if oldest_age > self._config.stale_after:
            log_event(
                logger,
                "outbox_pending_too_long",
                level=logging.ERROR,
                oldest_age_s=int(oldest_age.total_seconds()),
                batch_rows=batch_rows,
            )

    @staticmethod
    def _log_failure(settled: _Settled, batch_rows: int, error: BaseException) -> None:
        log_event(
            logger,
            "outbox_publish_failed",
            level=logging.WARNING,
            error_type=type(error).__name__,
            batch_rows=batch_rows,
            confirmed_rows=len(settled.published),
        )

    async def _publish(self, batch: Sequence[asyncpg.Record]) -> list[BaseException | None]:
        """Send the batch and return, per row in order, `None` if confirmed or why it was not."""
        acknowledgements: dict[int, asyncio.Future[Any]] = {}
        outcomes: dict[int, BaseException | None] = {}
        try:
            async with asyncio.timeout(self._config.publish_timeout_s):
                await self._send_rows(batch, acknowledgements, outcomes)
                if acknowledgements:
                    await asyncio.wait(acknowledgements.values())
        except TimeoutError:
            logger.debug("the batch was not fully confirmed in time")  # rows are settled below
        finally:
            # Also on cancellation: no acknowledgement is left waiting or unretrieved.
            for index, future in acknowledgements.items():
                if future.done() and not future.cancelled():
                    outcomes[index] = future.exception()
                else:
                    future.cancel()
        # A row without an outcome was not confirmed in time or never sent.
        return [outcomes.get(index, TimeoutError()) for index in range(len(batch))]

    async def _send_rows(
        self,
        batch: Sequence[asyncpg.Record],
        acknowledgements: dict[int, asyncio.Future[Any]],
        outcomes: dict[int, BaseException | None],
    ) -> None:
        for index, row in enumerate(batch):
            try:
                acknowledgements[index] = await self._producer.send(
                    row["topic"],
                    value=row["payload"].encode(),
                    key=str(row["partition_key"]).encode(),
                )
            except _PERMANENT_ERRORS as exc:
                outcomes[index] = exc
            except KafkaError as exc:
                outcomes[index] = exc
                return  # the rows behind would only queue up behind a send that fails


def _settle(batch: Sequence[asyncpg.Record], outcomes: Sequence[BaseException | None]) -> _Settled:
    """Walk the batch in `seq` order up to the first transient failure.

    Confirmed rows are published and permanently refused ones quarantined, until the first row
    that failed transiently: from there on nothing is marked, so a retry never skips a row and
    an event is never marked ahead of an earlier one that is still pending.
    """
    published: list[int] = []
    quarantined: list[tuple[int, str]] = []
    for row, outcome in zip(batch, outcomes, strict=True):
        if outcome is None:
            published.append(row["seq"])
        elif isinstance(outcome, _PERMANENT_ERRORS):
            quarantined.append((row["seq"], type(outcome).__name__))
        else:
            return _Settled(published, quarantined, outcome)
    return _Settled(published, quarantined, None)
