"""Orderly shutdown: the last publication follows the consumer, and one deadline bounds it all."""

import asyncio
import io
import json
import logging
import time
from collections.abc import Iterator

import pytest

from fleet.processor.bootstrap import _close_within, _stop_workers, _Workers
from fleet.shared.config import ProcessorSettings, load_processor_settings
from fleet.shared.logging import configure_logging
from fleet.shared.shutdown import ShutdownDeadline

pytestmark = pytest.mark.unit

ENV = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
    "DB_HOST": "db",
    "DB_NAME": "fleet",
    "PROCESSOR_DB_PASSWORD_FILE": "/run/secrets/processor_rw_password",
    "SHUTDOWN_WORKERS_TIMEOUT_S": "0.2",
    "SHUTDOWN_PUBLISH_TIMEOUT_S": "0.5",
    "SHUTDOWN_CLOSE_TIMEOUT_S": "0.3",
    "SHUTDOWN_DEADLINE_S": "10",
}
HANG_S = 60.0
BATCH_S = 0.05


def _settings(**overrides: str) -> ProcessorSettings:
    return load_processor_settings({**ENV, **overrides})


class FakeMonotonic:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class RecordingRelayLoop:
    """Records when and with which limit it was asked to publish for the last time."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.timeouts: list[float] = []

    async def flush(self, timeout_s: float) -> None:
        self.events.append("flush")
        self.timeouts.append(timeout_s)


async def _finishes_after(events: list[str], name: str, seconds: float) -> None:
    await asyncio.sleep(seconds)
    events.append(name)


async def _hangs() -> None:
    await asyncio.sleep(HANG_S)


def _workers(
    consumer: asyncio.Task[None] | None = None,
    sweeper: asyncio.Task[None] | None = None,
    relay: asyncio.Task[None] | None = None,
    events: list[str] | None = None,
) -> _Workers:
    log = events if events is not None else []
    return _Workers(
        consumer or asyncio.create_task(_finishes_after(log, "consumer-ended", 0)),
        sweeper or asyncio.create_task(_finishes_after(log, "sweeper-ended", 0)),
        relay or asyncio.create_task(_finishes_after(log, "relay-ended", 0)),
    )


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="processor", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


async def test_the_last_publication_comes_after_the_consumer_finished_its_batch() -> None:
    events: list[str] = []
    workers = _workers(
        consumer=asyncio.create_task(_finishes_after(events, "consumer-ended", BATCH_S)),
        events=events,
    )
    relay_loop = RecordingRelayLoop(events)

    await _stop_workers(_settings(), workers, relay_loop, ShutdownDeadline(10))

    # The relay loop ended at once; the batch in progress ended later; only then did it publish.
    assert events.index("consumer-ended") < events.index("flush")
    assert events.index("relay-ended") < events.index("consumer-ended")
    assert events.count("flush") == 1


async def test_a_worker_that_never_ends_is_cancelled_and_the_last_publication_still_happens(
    log_stream: io.StringIO,
) -> None:
    events: list[str] = []
    stuck = asyncio.create_task(_hangs())
    workers = _workers(consumer=stuck, events=events)
    relay_loop = RecordingRelayLoop(events)
    started = time.monotonic()

    failure = await _stop_workers(_settings(), workers, relay_loop, ShutdownDeadline(10))

    assert time.monotonic() - started < 2  # ended at its 0.2 s cap, not after a minute
    assert stuck.cancelled()
    assert failure is None  # a cancellation by the shutdown itself is not an error
    assert events.count("flush") == 1
    assert [e["event"] for e in map(json.loads, log_stream.getvalue().splitlines())].count(
        "shutdown_workers_cancelled"
    ) == 1


async def test_the_first_error_of_a_worker_is_returned_after_the_last_publication() -> None:
    events: list[str] = []

    async def dies() -> None:
        raise RuntimeError("consumer died")

    workers = _workers(consumer=asyncio.create_task(dies()), events=events)

    failure = await _stop_workers(
        _settings(), workers, RecordingRelayLoop(events), ShutdownDeadline(10)
    )

    assert isinstance(failure, RuntimeError)
    assert events.count("flush") == 1  # what was stored is published even when the consumer died


async def test_the_last_publication_gets_what_is_left_of_the_deadline() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(45, clock)
    deadline.begin()
    relay_loop = RecordingRelayLoop([])
    settings = _settings(SHUTDOWN_PUBLISH_TIMEOUT_S="3")

    await _stop_workers(settings, _workers(), relay_loop, deadline)
    clock.now += 43  # the workers took everything they were allowed
    await _stop_workers(settings, _workers(), relay_loop, deadline)

    assert relay_loop.timeouts[0] == 3.0  # its own cap while there is time
    assert relay_loop.timeouts[1] == pytest.approx(2.0)  # 45 - 43: the deadline limits it


async def test_the_workers_are_given_at_most_what_is_left_of_the_deadline() -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(0.1, clock)  # real time keeps running; the fake one is frozen
    deadline.begin()
    clock.now += 0.1  # the deadline is spent before the workers even start
    stuck = asyncio.create_task(_hangs())

    await _stop_workers(
        _settings(SHUTDOWN_WORKERS_TIMEOUT_S="20"),
        _workers(consumer=stuck),
        RecordingRelayLoop([]),
        deadline,
    )

    assert stuck.cancelled()


async def test_a_closure_that_hangs_is_abandoned_at_its_cap(log_stream: io.StringIO) -> None:
    started = time.monotonic()

    await _close_within("kafka-producer", _hangs, _settings(), ShutdownDeadline(10))

    assert time.monotonic() - started < 2
    entries = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    assert [e["resource"] for e in entries if e["event"] == "shutdown_close_timed_out"] == [
        "kafka-producer"
    ]


async def test_a_closure_is_abandoned_at_once_when_the_deadline_is_spent(
    log_stream: io.StringIO,
) -> None:
    clock = FakeMonotonic()
    deadline = ShutdownDeadline(45, clock)
    deadline.begin()
    clock.now += 45
    closed: list[str] = []

    async def close() -> None:
        await asyncio.sleep(0.05)
        closed.append("closed")

    await _close_within("database-pool", close, _settings(SHUTDOWN_CLOSE_TIMEOUT_S="5"), deadline)

    assert closed == []  # the cap alone (5 s) would have let it finish
    assert "shutdown_close_timed_out" in log_stream.getvalue()
