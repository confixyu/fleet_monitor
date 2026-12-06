"""CircuitBreaker: opens on consecutive transient failures, probes once, ignores other errors."""

import asyncio

import pytest

from fleet.shared.resilience import CircuitBreaker, CircuitOpen, CircuitState
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit

THRESHOLD = 5
RESET_S = 30.0


class Transient(Exception):  # noqa: N818 - test double
    pass


class Permanent(Exception):  # noqa: N818 - test double
    pass


class Dependency:
    """A callable dependency that counts how many times it really ran."""

    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None

    async def __call__(self) -> str:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return "ok"


def _breaker(clock: FixedClock) -> CircuitBreaker:
    return CircuitBreaker(clock, THRESHOLD, RESET_S, transient=(Transient,))


async def _fail(breaker: CircuitBreaker, dependency: Dependency, times: int) -> None:
    dependency.error = Transient("down")
    for _ in range(times):
        with pytest.raises(Transient):
            await breaker.call(dependency)


async def test_it_opens_after_five_consecutive_transient_failures() -> None:
    breaker = _breaker(FixedClock(T0))
    dependency = Dependency()

    await _fail(breaker, dependency, THRESHOLD - 1)
    assert breaker.state is CircuitState.CLOSED
    await _fail(breaker, dependency, 1)

    assert breaker.state is CircuitState.OPEN


async def test_a_success_resets_the_failure_count() -> None:
    breaker = _breaker(FixedClock(T0))
    dependency = Dependency()

    await _fail(breaker, dependency, THRESHOLD - 1)
    dependency.error = None
    await breaker.call(dependency)
    await _fail(breaker, dependency, THRESHOLD - 1)

    assert breaker.state is CircuitState.CLOSED


async def test_an_open_breaker_rejects_without_running_the_operation() -> None:
    breaker = _breaker(FixedClock(T0))
    dependency = Dependency()
    await _fail(breaker, dependency, THRESHOLD)
    calls_before = dependency.calls

    with pytest.raises(CircuitOpen):
        await breaker.call(dependency)

    assert dependency.calls == calls_before


async def test_after_the_reset_timeout_one_probe_closes_the_breaker_when_it_succeeds() -> None:
    clock = FixedClock(T0)
    breaker = _breaker(clock)
    dependency = Dependency()
    await _fail(breaker, dependency, THRESHOLD)

    clock.advance(RESET_S - 1)
    with pytest.raises(CircuitOpen):
        await breaker.call(dependency)
    clock.advance(1)
    dependency.error = None
    result = await breaker.call(dependency)

    assert result == "ok"
    assert breaker.state is CircuitState.CLOSED


async def test_a_failed_probe_reopens_the_breaker_for_another_full_timeout() -> None:
    clock = FixedClock(T0)
    breaker = _breaker(clock)
    dependency = Dependency()
    await _fail(breaker, dependency, THRESHOLD)

    clock.advance(RESET_S)
    await _fail(breaker, dependency, 1)
    assert breaker.state is CircuitState.OPEN
    clock.advance(RESET_S - 1)
    with pytest.raises(CircuitOpen):
        await breaker.call(dependency)


async def test_only_one_probe_runs_while_half_open() -> None:
    clock = FixedClock(T0)
    breaker = _breaker(clock)
    dependency = Dependency()
    await _fail(breaker, dependency, THRESHOLD)
    clock.advance(RESET_S)
    release = asyncio.Event()

    async def slow_probe() -> str:
        dependency.calls += 1
        await release.wait()
        return "ok"

    calls_before = dependency.calls
    probe = asyncio.create_task(breaker.call(slow_probe))
    await asyncio.sleep(0)
    with pytest.raises(CircuitOpen):
        await breaker.call(dependency)
    release.set()
    await probe

    assert dependency.calls == calls_before + 1
    assert breaker.state is CircuitState.CLOSED


async def test_a_non_transient_error_does_not_count_and_propagates() -> None:
    breaker = _breaker(FixedClock(T0))
    dependency = Dependency()
    dependency.error = Permanent("bad request")

    for _ in range(THRESHOLD * 2):
        with pytest.raises(Permanent):
            await breaker.call(dependency)

    assert breaker.state is CircuitState.CLOSED


async def test_a_cancelled_probe_frees_the_slot_for_the_next_one() -> None:
    clock = FixedClock(T0)
    breaker = _breaker(clock)
    dependency = Dependency()
    await _fail(breaker, dependency, THRESHOLD)
    clock.advance(RESET_S)

    async def hangs() -> str:
        await asyncio.Event().wait()
        return "never"

    probe = asyncio.create_task(breaker.call(hangs))
    await asyncio.sleep(0)
    probe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await probe
    dependency.error = None

    assert await breaker.call(dependency) == "ok"


async def test_a_late_success_does_not_close_a_breaker_that_opened_meanwhile() -> None:
    breaker = _breaker(FixedClock(T0))
    release = asyncio.Event()

    async def slow_success() -> str:
        await release.wait()
        return "ok"

    slow = asyncio.create_task(breaker.call(slow_success))
    await asyncio.sleep(0)
    await _fail(breaker, Dependency(), THRESHOLD)
    assert breaker.state is CircuitState.OPEN

    release.set()
    await slow

    assert breaker.state is CircuitState.OPEN
