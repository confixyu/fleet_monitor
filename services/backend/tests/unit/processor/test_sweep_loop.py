"""SweepLoop: periodic sweeps that survive database trouble and stop in order."""

import asyncio
import io
import json
import logging
from collections.abc import Iterator
from datetime import timedelta

import pytest

from fleet.processor.application.use_cases.sweep_vehicle_states import SweepSummary
from fleet.processor.domain.errors import StoreRejected, StoreUnavailable
from fleet.processor.interfaces.scheduler.sweep_loop import SweepLoop
from fleet.shared.logging import configure_logging
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.clock import FixedClock
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import (
    InMemoryTrackingStore,
    InMemoryZoneLocator,
    build_process_batch,
    build_sweep,
)
from tests.support.tracking import CRITICAL, T0, make_point, new_tracking

pytestmark = pytest.mark.unit

INTERVAL_S = 0.01
BASE_S = 0.002
MAX_S = 0.008
BACKOFF = BackoffPolicy(base_s=BASE_S, max_s=MAX_S)


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="processor", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


def _entries(stream: io.StringIO, event: str) -> list[dict[str, object]]:
    entries = [json.loads(line) for line in stream.getvalue().splitlines()]
    return [e for e in entries if e["event"] == event]


async def _store_with_a_silent_vehicle() -> InMemoryTrackingStore:
    tracking = new_tracking()
    store = InMemoryTrackingStore({tracking.vehicle_id: tracking.plate})
    batch = build_process_batch(
        InMemoryTelemetryHistory(), store, InMemoryZoneLocator(lambda _p: [CRITICAL])
    )
    await batch.execute([make_point(0, speed=30)])
    return store


def _loop(store: InMemoryTrackingStore, stop: asyncio.Event | None = None) -> SweepLoop:
    clock = FixedClock(T0 + timedelta(minutes=6))
    return SweepLoop(build_sweep(store, clock), INTERVAL_S, BACKOFF, stop or asyncio.Event())


async def test_a_sweep_that_acted_logs_its_counts_without_coordinates(
    log_stream: io.StringIO,
) -> None:
    store = await _store_with_a_silent_vehicle()

    await _loop(store).run_once()

    [entry] = _entries(log_stream, "sweep_completed")
    assert (entry["candidates"], entry["events"]) == (1, 1)
    assert (entry["state_changes"], entry["stops_opened"], entry["stops_closed"]) == (1, 0, 0)
    assert entry["alerts"] == 0
    assert isinstance(entry["duration_ms"], int | float)
    output = log_stream.getvalue()
    assert "4.65" not in output
    assert '"lat"' not in output


async def test_a_sweep_that_found_nothing_stays_quiet(log_stream: io.StringIO) -> None:
    store = InMemoryTrackingStore({})

    await _loop(store).run_once()

    assert _entries(log_stream, "sweep_completed") == []


class _FlakySweep:
    """Fails like the database does on its first two calls, then sweeps for real."""

    def __init__(self, store: InMemoryTrackingStore) -> None:
        self._store = store
        self.calls = 0

    async def execute(self) -> SweepSummary:
        self.calls += 1
        if self.calls == 1:
            raise StoreUnavailable("database did not answer")
        if self.calls == 2:
            raise StoreRejected("23505")
        return await build_sweep(self._store, FixedClock(T0 + timedelta(minutes=6))).execute()


async def test_any_failure_of_a_cycle_is_logged_and_the_next_one_runs(
    log_stream: io.StringIO,
) -> None:
    store = await _store_with_a_silent_vehicle()
    loop = SweepLoop(_FlakySweep(store), INTERVAL_S, BACKOFF, asyncio.Event())  # type: ignore[arg-type]

    await loop.run_once()
    await loop.run_once()
    await loop.run_once()  # does not raise at any point

    failed = _entries(log_stream, "sweep_failed")
    assert [(e["error_type"], e["level"]) for e in failed] == [
        ("StoreUnavailable", "WARNING"),
        ("StoreRejected", "WARNING"),
    ]
    assert failed[1]["sqlstate"] == "23505"
    assert len(_entries(log_stream, "sweep_completed")) == 1


async def test_an_unclassified_error_no_longer_ends_the_loop(log_stream: io.StringIO) -> None:
    """M6: a bug in one cycle (a poisoned row) must not take the process down with it."""
    store = await _store_with_a_silent_vehicle()
    store.fail_commits(1)  # a RuntimeError out of the unit of work
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(store, stop).run())

    await asyncio.sleep(INTERVAL_S * 10)
    assert not task.done()  # still alive after the failure and the cycles that followed
    stop.set()
    await asyncio.wait_for(task, 5)

    [failure] = _entries(log_stream, "sweep_failed")
    assert (failure["error_type"], failure["level"]) == ("RuntimeError", "ERROR")
    assert len(_entries(log_stream, "sweep_completed")) == 1  # the next cycle did its work


class _AlwaysFailing:
    async def execute(self) -> SweepSummary:
        raise StoreUnavailable("database did not answer")


async def test_consecutive_failures_wait_longer_up_to_the_ceiling_and_a_success_resets_it(
    log_stream: io.StringIO,
) -> None:
    store = await _store_with_a_silent_vehicle()
    failing = SweepLoop(_AlwaysFailing(), INTERVAL_S, BACKOFF, asyncio.Event())  # type: ignore[arg-type]

    delays = [await failing.run_once() for _ in range(5)]

    ceilings = [min(MAX_S, BASE_S * 2**n) for n in range(5)]
    assert all(0 <= delay <= ceiling for delay, ceiling in zip(delays, ceilings, strict=True))
    assert [e["consecutive_failures"] for e in _entries(log_stream, "sweep_failed")] == [
        1,
        2,
        3,
        4,
        5,
    ]
    healthy = _loop(store)
    assert await healthy.run_once() == INTERVAL_S  # a healthy cycle waits the normal interval


async def test_the_loop_sweeps_repeatedly_and_stops_after_the_cycle_in_progress() -> None:
    store = await _store_with_a_silent_vehicle()
    stop = asyncio.Event()
    loop = _loop(store, stop)
    task = asyncio.create_task(loop.run())
    await asyncio.sleep(INTERVAL_S * 5)

    stop.set()
    await asyncio.wait_for(task, 5)

    assert store.transactions >= 3  # swept more than once


async def test_the_loop_counts_its_consecutive_failures_and_the_first_success_resets_them() -> None:
    store = await _store_with_a_silent_vehicle()
    failing = SweepLoop(_AlwaysFailing(), INTERVAL_S, BACKOFF, asyncio.Event())  # type: ignore[arg-type]
    assert failing.consecutive_failures == 0

    for expected in (1, 2, 3):
        await failing.run_once()
        assert failing.consecutive_failures == expected

    healthy = _loop(store)
    healthy._failures.consecutive = 3  # noqa: SLF001 - a streak that a good cycle must end
    await healthy.run_once()
    assert healthy.consecutive_failures == 0
