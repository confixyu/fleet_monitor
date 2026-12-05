"""Runs `SweepVehicleStates` on a timer (design decisions 7 and 9)."""

import asyncio
import dataclasses
import logging
import time

from fleet.processor.application.use_cases.sweep_vehicle_states import SweepVehicleStates
from fleet.processor.interfaces.scheduler.cycle_failures import CycleFailures, log_cycle_failure
from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy

logger = logging.getLogger(__name__)

MS_PER_SECOND = 1000


class SweepLoop:
    def __init__(
        self,
        sweep: SweepVehicleStates,
        interval_s: float,
        backoff: BackoffPolicy,
        stop: asyncio.Event,
    ) -> None:
        self._sweep = sweep
        self._interval_s = interval_s
        self._failures = CycleFailures(backoff)
        self._stop = stop

    @property
    def consecutive_failures(self) -> int:
        """Cycles failed in a row; 0 after the first good one. Read by `/health`."""
        return self._failures.consecutive

    async def run(self) -> None:
        """Sweep until `stop` is set; a sweep in progress is finished first.

        A failed sweep never ends the loop: it is logged and the next one waits longer, with each
        failure in a row, up to the ceiling of the backoff. The sweeper is a periodic check, so
        trying again at the next cycle loses nothing, and ending it would take the process (and the
        ingestion) down for a state that heals by itself or a bug that only this cycle has.
        """
        while not self._stop.is_set():
            delay_s = await self.run_once()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay_s)
            except TimeoutError:
                continue

    async def run_once(self) -> float:
        """One sweep, whatever happens. Returns how long to wait before the next one."""
        started = time.perf_counter()
        try:
            summary = await self._sweep.execute()
        except Exception as exc:  # noqa: BLE001 - isolated and logged: see `run`
            delay_s = self._failures.failed()
            log_cycle_failure(logger, "sweep_failed", exc, delay_s, self._failures.consecutive)
            return delay_s
        self._failures.recovered()
        if summary.candidates:  # a sweep that found nothing is not worth a line every cycle
            # Counts and duration only: never a position or a plate (D5).
            log_event(
                logger,
                "sweep_completed",
                candidates=summary.candidates,
                events=summary.events,
                duration_ms=round((time.perf_counter() - started) * MS_PER_SECOND, 1),
                **dataclasses.asdict(summary.counts),
            )
        return self._interval_s
