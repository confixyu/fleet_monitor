"""Retries with exponential backoff and full jitter, and a circuit breaker."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fleet.shared.clock import Clock


class RetriesExhausted(Exception):  # noqa: N818 - reads better as a state than as an error name
    """Raised when `max_attempts` is reached; the last error is chained as the cause."""


@dataclass(frozen=True, slots=True)
class BackoffPolicy:
    """Delay ceiling for attempt n is `min(max_s, base_s * 2**n)`; `None` attempts = unbounded."""

    base_s: float
    max_s: float
    max_attempts: int | None = None


# Caps the exponent so unbounded retries never overflow the float multiplication.
_MAX_EXPONENT = 32


async def _real_sleep(delay_s: float) -> None:
    await asyncio.sleep(delay_s)


def _full_jitter(ceiling_s: float) -> float:
    return random.uniform(0.0, ceiling_s)  # noqa: S311 - jitter, not cryptography


def backoff_delay(
    policy: BackoffPolicy, failures: int, jitter: Callable[[float], float] = _full_jitter
) -> float:
    """Delay after the `failures`-th consecutive failure (1 for the first), with full jitter."""
    ceiling = min(policy.max_s, policy.base_s * 2 ** min(failures - 1, _MAX_EXPONENT))
    return jitter(ceiling)


async def retry_with_backoff[T](
    operation: Callable[[], Awaitable[T]],
    retryable: tuple[type[BaseException], ...],
    policy: BackoffPolicy,
    sleep: Callable[[float], Awaitable[None]] = _real_sleep,
    jitter: Callable[[float], float] = _full_jitter,
) -> T:
    """Run `operation`, retrying `retryable` errors; any other error propagates at once.

    `sleep` and `jitter` are injectable so tests control time and randomness.
    """
    attempt = 0
    while True:
        try:
            return await operation()
        except retryable as exc:
            attempt += 1
            if policy.max_attempts is not None and attempt >= policy.max_attempts:
                raise RetriesExhausted(f"gave up after {attempt} attempts") from exc
            await sleep(backoff_delay(policy, attempt, jitter))


class CircuitOpen(Exception):  # noqa: N818 - reads better as a state than as an error name
    """The breaker is open (or a probe is already running): the operation was not executed."""


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Stops calling a dependency that keeps failing, and probes it again after a pause.

    - `closed`: calls run; `failure_threshold` transient failures in a row open it.
    - `open`: calls are rejected with `CircuitOpen` without running (no I/O, so no waiting)
      until `reset_timeout_s` (measured with the injected `Clock`) has passed.
    - `half_open`: exactly one probe call runs; success closes it, a transient failure reopens it
      for another full timeout. Other callers are rejected while the probe runs.

    Only exceptions of the `transient` types count as failures. Any other exception propagates
    untouched and counts as the dependency having answered (a 4xx is not an outage), so it resets
    the failure count. A probe that is cancelled frees the slot for the next one.
    One breaker per dependency, shared by every request of the process; it is not thread-safe
    (single event loop), and `call` never awaits between reading and changing the state.
    """

    def __init__(
        self,
        clock: Clock,
        failure_threshold: int,
        reset_timeout_s: float,
        transient: tuple[type[BaseException], ...],
    ) -> None:
        self._clock = clock
        self._failure_threshold = failure_threshold
        self._reset_timeout_s = reset_timeout_s
        self._transient = transient
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: datetime | None = None
        self._probe_running = False

    @property
    def state(self) -> CircuitState:
        """The state as of now: an open breaker whose pause ended reads as half-open."""
        if self._state is CircuitState.OPEN and self._pause_is_over():
            return CircuitState.HALF_OPEN
        return self._state

    def _pause_is_over(self) -> bool:
        assert self._opened_at is not None  # noqa: S101 - set whenever the state is OPEN
        elapsed = (self._clock.now() - self._opened_at).total_seconds()
        return elapsed >= self._reset_timeout_s

    def _admit(self) -> bool:
        """Whether this call may run; True for a probe means it now owns the probe slot."""
        current = self.state
        if current is CircuitState.CLOSED:
            return False
        if current is CircuitState.OPEN or self._probe_running:
            raise CircuitOpen("circuit breaker is open")
        self._state = CircuitState.HALF_OPEN
        self._probe_running = True
        return True

    def _open(self) -> None:
        self._state = CircuitState.OPEN
        self._opened_at = self._clock.now()
        self._failures = 0

    def _counts(self, is_probe: bool) -> bool:
        """Whether the outcome of a call says something about the dependency now.

        A call admitted while closed that ends after the breaker opened is stale: it must neither
        close the breaker nor extend its pause. Only the probe decides while it is not closed.
        """
        return is_probe or self._state is CircuitState.CLOSED

    def _record_failure(self, is_probe: bool) -> None:
        if not self._counts(is_probe):
            return
        self._failures += 1
        if is_probe or self._failures >= self._failure_threshold:
            self._open()

    def _record_answer(self, is_probe: bool) -> None:
        if self._counts(is_probe):
            self._state = CircuitState.CLOSED
            self._failures = 0

    async def call[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        """Run `operation` through the breaker; raises `CircuitOpen` when it is not admitted."""
        is_probe = self._admit()
        try:
            result = await operation()
        except self._transient:
            self._record_failure(is_probe)
            raise
        except Exception:
            self._record_answer(is_probe)
            raise
        except BaseException:
            # Cancelled: nothing was learned about the dependency; a probe hands its slot back.
            if is_probe:
                self._state = CircuitState.OPEN
            raise
        else:
            self._record_answer(is_probe)
            return result
        finally:
            if is_probe:
                self._probe_running = False
