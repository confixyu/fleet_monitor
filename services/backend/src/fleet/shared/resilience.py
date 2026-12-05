"""Retries with exponential backoff and full jitter."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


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
            ceiling = min(policy.max_s, policy.base_s * 2 ** min(attempt - 1, _MAX_EXPONENT))
            await sleep(jitter(ceiling))
