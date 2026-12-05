"""The login limiter: 5 attempts per window and IP, in memory, bounded (ADR-017 section 5)."""

import pytest

from fleet.fleet_api.interfaces.http.login_rate_limiter import LoginRateLimiter
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit

WINDOW_S = 60.0


def _limiter(clock: FixedClock, max_tracked: int = 10_000) -> LoginRateLimiter:
    return LoginRateLimiter(clock, 5, WINDOW_S, max_tracked)


def test_the_sixth_attempt_in_the_window_is_refused() -> None:
    limiter = _limiter(FixedClock(T0))

    results = [limiter.allow("10.0.0.1") for _ in range(6)]

    assert results == [True] * 5 + [False]


def test_each_address_has_its_own_budget() -> None:
    limiter = _limiter(FixedClock(T0))
    for _ in range(5):
        limiter.allow("10.0.0.1")

    assert limiter.allow("10.0.0.1") is False
    assert limiter.allow("10.0.0.2") is True


def test_the_budget_comes_back_when_the_window_passes() -> None:
    clock = FixedClock(T0)
    limiter = _limiter(clock)
    for _ in range(5):
        limiter.allow("10.0.0.1")
    clock.advance(WINDOW_S - 1)
    assert limiter.allow("10.0.0.1") is False

    clock.advance(2)

    assert limiter.allow("10.0.0.1") is True


def test_refused_attempts_do_not_extend_the_lock() -> None:
    clock = FixedClock(T0)
    limiter = _limiter(clock)
    for _ in range(5):
        limiter.allow("10.0.0.1")
    for _ in range(100):
        clock.advance(0.5)
        limiter.allow("10.0.0.1")  # refused, 50 s in total

    clock.advance(11)

    assert limiter.allow("10.0.0.1") is True


def test_the_number_of_tracked_addresses_is_bounded() -> None:
    limiter = _limiter(FixedClock(T0), max_tracked=3)

    for number in range(10):
        limiter.allow(f"10.0.0.{number}")

    assert limiter.tracked() == 3
