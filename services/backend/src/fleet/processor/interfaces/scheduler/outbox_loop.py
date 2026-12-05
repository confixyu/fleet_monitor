"""Runs the outbox relay on a schedule (design decisions 6 and 9).

It publishes every `interval_s`, sooner when the consumer commits (`wake`), purges published rows
every `purge_interval_s` (when it also counts the quarantined rows, for `/health`). It does not
publish at shutdown by itself: the caller calls `flush` once the consumer has finished its batch,
so what that batch registered goes out too.

A failed cycle never ends the loop and has no limit of retries. The outbox is the buffer: while
Kafka (or the database) is down the events stay in the table, nothing is lost, and the consumer
keeps ingesting. Giving up would leave the process alive without publishing, and ending it would
stop the ingestion for something that heals by itself. The wait grows with each failure in a row
up to a ceiling (`BackoffPolicy`), and an event pending for too long is logged as an error by the
relay itself, which is the signal for a person. Only the death of the consumer ends the process.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from fleet.processor.interfaces.scheduler.cycle_failures import CycleFailures, log_cycle_failure
from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy

logger = logging.getLogger(__name__)


class OutboxRelayPort(Protocol):
    """The part of `OutboxRelay` the loop drives."""

    async def publish_pending(self) -> int: ...

    async def purge_published(self) -> int: ...

    async def count_quarantined(self) -> int: ...


@dataclass(frozen=True, slots=True)
class OutboxLoopConfig:
    interval_s: float  # `OUTBOX_RELAY_INTERVAL_S`: pause between passes when caught up
    purge_interval_s: float  # `OUTBOX_PURGE_INTERVAL_S`
    backoff: BackoffPolicy  # waits between cycles while they keep failing
    monotonic: Callable[[], float] = time.monotonic  # injectable so tests move time by hand


class OutboxLoop:
    def __init__(
        self,
        relay: OutboxRelayPort,
        config: OutboxLoopConfig,
        wake: asyncio.Event,
        stop: asyncio.Event,
    ) -> None:
        self._relay = relay
        self._config = config
        self._wake = wake
        self._stop = stop
        self._failures = CycleFailures(config.backoff)
        self._next_purge = config.monotonic()
        self._quarantined = 0

    @property
    def consecutive_failures(self) -> int:
        """Cycles failed in a row; 0 after the first good one. Read by `/health`."""
        return self._failures.consecutive

    @property
    def quarantined_rows(self) -> int:
        """Rows the broker refused for good at the last count (0 before the first): `/health`."""
        return self._quarantined

    async def run(self) -> None:
        """Publish and purge until `stop` is set."""
        while not self._stop.is_set():
            self._wake.clear()  # a commit after this point starts the next pass at once
            delay_s = await self.run_cycle()
            await self._rest(delay_s)

    async def run_cycle(self) -> float:
        """One publish pass and, when due, one purge and count. Returns how long to rest afterwards.

        Anything that goes wrong is logged here and the loop lives on: a bug in one cycle must not
        take the process down with the ingestion.
        """
        delay_s = await self._publish()
        await self._housekeeping_if_due()  # also while Kafka fails: published rows still age out
        return delay_s

    async def _publish(self) -> float:
        try:
            await self._relay.publish_pending()
        except Exception as exc:  # noqa: BLE001 - isolated and logged: see the module docstring
            delay_s = self._failures.failed()
            log_cycle_failure(
                logger, "outbox_cycle_failed", exc, delay_s, self._failures.consecutive
            )
            return delay_s
        self._failures.recovered()
        return self._config.interval_s

    async def _housekeeping_if_due(self) -> None:
        now = self._config.monotonic()
        if now < self._next_purge:
            return
        self._next_purge = now + self._config.purge_interval_s
        await self._purge()
        await self._count_quarantined()

    async def _purge(self) -> None:
        try:
            purged = await self._relay.purge_published()
        except Exception as exc:  # noqa: BLE001 - a failed purge only postpones the cleanup
            log_cycle_failure(logger, "outbox_purge_failed", exc, self._config.purge_interval_s, 1)
            return
        if purged:
            log_event(logger, "outbox_purged", purged=purged)

    async def _count_quarantined(self) -> None:
        try:
            self._quarantined = await self._relay.count_quarantined()
        except Exception as exc:  # noqa: BLE001 - the last known count stays until the next try
            log_cycle_failure(
                logger, "outbox_quarantine_count_failed", exc, self._config.purge_interval_s, 1
            )

    async def _rest(self, delay_s: float) -> None:
        """Wait for `delay_s`, for a commit of the consumer or for the stop, whichever is first."""
        waiting = {
            asyncio.ensure_future(self._wake.wait()),
            asyncio.ensure_future(self._stop.wait()),
        }
        try:
            await asyncio.wait(waiting, timeout=delay_s, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in waiting:
                task.cancel()

    async def flush(self, timeout_s: float) -> None:
        """One last, bounded attempt to publish, for the caller to make once nothing registers more.

        What the consumer committed just before the stop goes out now, not at the next start.
        Whatever does not make it stays pending: nothing is lost.
        """
        try:
            async with asyncio.timeout(timeout_s):
                await self._relay.publish_pending()
        except Exception as exc:  # noqa: BLE001 - whatever is left stays pending: nothing is lost
            log_event(
                logger,
                "outbox_final_publish_skipped",
                level=logging.WARNING,
                error_type=type(exc).__name__,
            )
