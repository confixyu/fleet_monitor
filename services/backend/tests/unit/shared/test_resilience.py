"""retry_with_backoff: full jitter, capped delay, stops on non-retryable errors."""

import pytest

from fleet.shared.resilience import (
    BackoffPolicy,
    RetriesExhausted,
    backoff_delay,
    retry_with_backoff,
)


class Flaky:
    def __init__(self, failures: int, error: type[Exception] = ConnectionError) -> None:
        self.calls = 0
        self._failures = failures
        self._error = error

    async def __call__(self) -> str:
        self.calls += 1
        if self.calls <= self._failures:
            raise self._error("down")
        return "ok"


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


def _upper_bound(_: float) -> float:
    return _  # jitter that always picks the ceiling


@pytest.mark.unit
async def test_returns_result_after_transient_failures() -> None:
    sleeps = Sleeps()
    op = Flaky(failures=2)

    result = await retry_with_backoff(
        op, (ConnectionError,), BackoffPolicy(base_s=1.0, max_s=30.0), sleeps, _upper_bound
    )

    assert result == "ok"
    assert op.calls == 3
    assert sleeps.delays == [1.0, 2.0]


@pytest.mark.unit
async def test_delays_never_exceed_the_maximum() -> None:
    sleeps = Sleeps()
    op = Flaky(failures=10)

    await retry_with_backoff(
        op, (ConnectionError,), BackoffPolicy(base_s=1.0, max_s=5.0), sleeps, _upper_bound
    )

    assert max(sleeps.delays) == 5.0
    assert sleeps.delays[:3] == [1.0, 2.0, 4.0]


@pytest.mark.unit
async def test_full_jitter_draws_between_zero_and_the_ceiling() -> None:
    ceilings: list[float] = []

    def jitter(ceiling: float) -> float:
        ceilings.append(ceiling)
        return ceiling / 2

    sleeps = Sleeps()
    await retry_with_backoff(
        Flaky(failures=2),
        (ConnectionError,),
        BackoffPolicy(base_s=1.0, max_s=30.0),
        sleeps,
        jitter,
    )

    assert ceilings == [1.0, 2.0]
    assert sleeps.delays == [0.5, 1.0]


@pytest.mark.unit
async def test_non_retryable_error_stops_immediately() -> None:
    sleeps = Sleeps()
    op = Flaky(failures=5, error=ValueError)

    with pytest.raises(ValueError, match="down"):
        await retry_with_backoff(
            op, (ConnectionError,), BackoffPolicy(base_s=1.0, max_s=30.0), sleeps, _upper_bound
        )

    assert op.calls == 1
    assert sleeps.delays == []


@pytest.mark.unit
async def test_max_attempts_bounds_the_retries() -> None:
    op = Flaky(failures=10)

    with pytest.raises(RetriesExhausted):
        await retry_with_backoff(
            op,
            (ConnectionError,),
            BackoffPolicy(base_s=1.0, max_s=30.0, max_attempts=3),
            Sleeps(),
            _upper_bound,
        )

    assert op.calls == 3


@pytest.mark.unit
def test_backoff_delay_grows_with_the_failure_count_up_to_the_maximum() -> None:
    policy = BackoffPolicy(base_s=1.0, max_s=5.0)

    delays = [backoff_delay(policy, failures, _upper_bound) for failures in range(1, 6)]

    assert delays == [1.0, 2.0, 4.0, 5.0, 5.0]


@pytest.mark.unit
def test_backoff_delay_never_overflows_after_a_very_long_outage() -> None:
    assert backoff_delay(BackoffPolicy(1.0, 30.0), 10**6, _upper_bound) == 30.0
