"""Starts the Kafka producer with bounded retries so a late broker does not kill the process."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from aiokafka.errors import KafkaError

from fleet.shared.logging import log_event
from fleet.shared.resilience import BackoffPolicy, retry_with_backoff

logger = logging.getLogger(__name__)

_RETRYABLE = (KafkaError, OSError)
_CLEANUP_TIMEOUT_S = 5.0


class StartupDependencyUnavailable(Exception):  # noqa: N818 - a state, like RetriesExhausted
    """A dependency did not come up within the startup budget; the process should exit."""


async def _discard(producer: Any) -> None:
    """Best-effort stop of a producer whose start failed, so its sockets are not leaked."""
    with suppress(*_RETRYABLE, TimeoutError):
        await asyncio.wait_for(producer.stop(), _CLEANUP_TIMEOUT_S)


async def start_with_retry[P](
    build: Callable[[], P], timeout_s: float, backoff: BackoffPolicy
) -> P:
    """Build and start a producer, retrying with backoff and jitter for at most `timeout_s`.

    A fresh producer is built for each attempt because a failed `start()` leaves it unusable.
    Raises `StartupDependencyUnavailable` once the budget is spent (Compose then restarts it).
    """

    async def attempt() -> P:
        producer = build()
        try:
            await producer.start()  # type: ignore[attr-defined]
        except _RETRYABLE:
            await _discard(producer)
            raise
        return producer

    try:
        async with asyncio.timeout(timeout_s):
            return await retry_with_backoff(attempt, _RETRYABLE, backoff)
    except TimeoutError:
        log_event(
            logger,
            "startup_dependency_unavailable",
            level=logging.ERROR,
            dependency="kafka",
            waited_s=timeout_s,
        )
        raise StartupDependencyUnavailable("kafka did not become available in time") from None
