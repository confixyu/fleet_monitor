"""OutboxLoop: isolates the failures of a cycle, backs off, wakes on commit, flushes on demand."""

import asyncio
import io
import json
import logging
from collections.abc import Iterator
from dataclasses import replace

import pytest

from fleet.processor.domain.errors import StoreUnavailable
from fleet.processor.interfaces.scheduler.outbox_loop import OutboxLoop, OutboxLoopConfig
from fleet.shared.logging import configure_logging
from fleet.shared.resilience import BackoffPolicy

pytestmark = pytest.mark.unit

BASE_S = 0.002
MAX_S = 0.008
LONG_S = 60.0
FINAL_TIMEOUT_S = 0.05
CONFIG = OutboxLoopConfig(
    interval_s=0.005,
    purge_interval_s=LONG_S,
    backoff=BackoffPolicy(base_s=BASE_S, max_s=MAX_S),
)


class FakeMonotonic:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeRelay:
    """Fails the way it is told, in order, and then works; counts what it was asked."""

    def __init__(self, publish_errors: list[Exception] | None = None) -> None:
        self.publish_errors = list(publish_errors or [])
        self.purge_error: Exception | None = None
        self.quarantined = 0
        self.count_error: Exception | None = None
        self.counts = 0
        self.publishes = 0
        self.purges = 0
        self.hang_publish_from: int | None = None

    async def publish_pending(self) -> int:
        self.publishes += 1
        if self.hang_publish_from is not None and self.publishes >= self.hang_publish_from:
            await asyncio.sleep(LONG_S)
        if self.publish_errors:
            raise self.publish_errors.pop(0)
        return 0

    async def count_quarantined(self) -> int:
        self.counts += 1
        if self.count_error is not None:
            raise self.count_error
        return self.quarantined

    async def purge_published(self) -> int:
        self.purges += 1
        if self.purge_error is not None:
            raise self.purge_error
        return 3


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="processor", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


def _entries(stream: io.StringIO, event: str) -> list[dict[str, object]]:
    entries = [json.loads(line) for line in stream.getvalue().splitlines()]
    return [e for e in entries if e["event"] == event]


def _loop(
    relay: FakeRelay,
    *,
    wake: asyncio.Event | None = None,
    stop: asyncio.Event | None = None,
    **overrides: object,
) -> OutboxLoop:
    return OutboxLoop(
        relay, replace(CONFIG, **overrides), wake or asyncio.Event(), stop or asyncio.Event()
    )  # type: ignore[arg-type]


async def _until(condition: object, seconds: float = 5.0) -> None:
    async with asyncio.timeout(seconds):
        while not condition():  # type: ignore[operator]  # noqa: ASYNC110 - polls a fake
            await asyncio.sleep(0.001)


async def test_an_unclassified_error_in_a_cycle_is_logged_and_the_loop_goes_on(
    log_stream: io.StringIO,
) -> None:
    relay = FakeRelay([RuntimeError("a bug"), StoreUnavailable("down")])
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(relay, stop=stop).run())

    await _until(lambda: relay.publishes >= 4)
    stop.set()
    await asyncio.wait_for(task, 5)  # the loop never died

    failed = _entries(log_stream, "outbox_cycle_failed")
    assert [(e["error_type"], e["level"]) for e in failed] == [
        ("RuntimeError", "ERROR"),  # unexpected: an error
        ("StoreUnavailable", "WARNING"),  # expected: a warning
    ]
    assert "a bug" not in log_stream.getvalue()  # the type, not the message


async def test_consecutive_failures_wait_longer_up_to_the_ceiling_and_a_success_resets_it(
    log_stream: io.StringIO,
) -> None:
    relay = FakeRelay([StoreUnavailable("x")] * 5)
    loop = _loop(relay)

    delays = [await loop.run_cycle() for _ in range(5)]
    await loop.run_cycle()  # the relay works again: the streak ends
    relay.publish_errors.append(StoreUnavailable("x"))
    after_recovery = await loop.run_cycle()

    ceilings = [min(MAX_S, BASE_S * 2**n) for n in range(5)]
    assert all(0 <= delay <= ceiling for delay, ceiling in zip(delays, ceilings, strict=True))
    failed = _entries(log_stream, "outbox_cycle_failed")
    assert [e["consecutive_failures"] for e in failed] == [1, 2, 3, 4, 5, 1]
    assert after_recovery <= BASE_S


async def test_a_commit_of_the_consumer_wakes_the_relay_before_the_interval() -> None:
    relay = FakeRelay()
    wake = asyncio.Event()
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(relay, wake=wake, stop=stop, interval_s=LONG_S).run())
    await _until(lambda: relay.publishes == 1)
    await asyncio.sleep(0.02)
    assert relay.publishes == 1  # resting for a minute

    wake.set()
    await _until(lambda: relay.publishes == 2)  # no waiting for the minute

    stop.set()
    await asyncio.wait_for(task, 5)


async def test_a_commit_during_a_pass_is_not_lost() -> None:
    """The signal is cleared before the pass starts, so one set during it starts the next pass."""
    wake = asyncio.Event()

    class WakesDuringTheFirstPass(FakeRelay):
        async def publish_pending(self) -> int:
            if self.publishes == 0:
                wake.set()  # the consumer commits while the relay is publishing
            return await super().publish_pending()

    relay = WakesDuringTheFirstPass()
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(relay, wake=wake, stop=stop, interval_s=LONG_S).run())

    await _until(lambda: relay.publishes == 2)

    stop.set()
    await asyncio.wait_for(task, 5)


async def test_stopping_during_a_long_rest_returns_at_once_without_publishing_again() -> None:
    """The last attempt is not the loop's: the caller makes it once the consumer has finished."""
    relay = FakeRelay()
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(relay, stop=stop, interval_s=LONG_S).run())
    await _until(lambda: relay.publishes == 1)

    stop.set()
    await asyncio.wait_for(task, 5)

    assert relay.publishes == 1


async def test_flush_publishes_what_is_pending_once() -> None:
    relay = FakeRelay()

    await _loop(relay).flush(FINAL_TIMEOUT_S)

    assert relay.publishes == 1


async def test_flush_is_bounded_and_its_failure_does_not_raise(log_stream: io.StringIO) -> None:
    relay = FakeRelay()
    relay.hang_publish_from = 1  # the last attempt never answers

    async with asyncio.timeout(FINAL_TIMEOUT_S + 2):
        await _loop(relay).flush(FINAL_TIMEOUT_S)  # ended by its own timeout

    assert [e["error_type"] for e in _entries(log_stream, "outbox_final_publish_skipped")] == [
        "TimeoutError"
    ]


async def test_flush_swallows_a_broker_error_and_leaves_the_rows_pending(
    log_stream: io.StringIO,
) -> None:
    await _loop(FakeRelay([StoreUnavailable("down")])).flush(FINAL_TIMEOUT_S)

    assert [e["error_type"] for e in _entries(log_stream, "outbox_final_publish_skipped")] == [
        "StoreUnavailable"
    ]


async def test_the_loop_reports_how_many_rows_are_quarantined() -> None:
    relay = FakeRelay()
    relay.quarantined = 2
    loop = _loop(relay)
    assert loop.quarantined_rows == 0  # nothing is known before the first cycle

    await loop.run_cycle()

    assert loop.quarantined_rows == 2


async def test_the_quarantine_count_is_refreshed_with_the_purge_schedule() -> None:
    clock = FakeMonotonic()
    relay = FakeRelay()
    loop = _loop(relay, monotonic=clock, purge_interval_s=100.0)
    await loop.run_cycle()
    relay.quarantined = 1
    await loop.run_cycle()
    assert (relay.counts, loop.quarantined_rows) == (1, 0)  # not due yet

    clock.now += 101
    await loop.run_cycle()

    assert (relay.counts, loop.quarantined_rows) == (2, 1)


async def test_a_failed_count_keeps_the_last_known_value_and_is_not_a_failed_cycle(
    log_stream: io.StringIO,
) -> None:
    clock = FakeMonotonic()
    relay = FakeRelay()
    relay.quarantined = 3
    loop = _loop(relay, monotonic=clock, purge_interval_s=100.0)
    await loop.run_cycle()
    relay.count_error = StoreUnavailable("timeout")
    clock.now += 101

    await loop.run_cycle()  # does not raise

    assert loop.quarantined_rows == 3
    assert loop.consecutive_failures == 0
    assert [e["event"] for e in _entries(log_stream, "outbox_quarantine_count_failed")] == [
        "outbox_quarantine_count_failed"
    ]


async def test_the_purge_runs_when_due_and_not_before(log_stream: io.StringIO) -> None:
    clock = FakeMonotonic()
    relay = FakeRelay()
    loop = _loop(relay, monotonic=clock, purge_interval_s=100.0)

    await loop.run_cycle()
    await loop.run_cycle()
    assert relay.purges == 1  # the first one at start; the next is 100 s away

    clock.now += 101
    await loop.run_cycle()

    assert relay.purges == 2
    assert [e["purged"] for e in _entries(log_stream, "outbox_purged")] == [3, 3]


async def test_a_failed_purge_is_logged_and_publishing_goes_on(log_stream: io.StringIO) -> None:
    relay = FakeRelay()
    relay.purge_error = StoreUnavailable("timeout")
    loop = _loop(relay)

    delay = await loop.run_cycle()  # does not raise

    assert delay == CONFIG.interval_s  # the pass itself was healthy
    assert [e["event"] for e in _entries(log_stream, "outbox_purge_failed")] == [
        "outbox_purge_failed"
    ]


async def test_the_purge_also_runs_while_publishing_fails() -> None:
    relay = FakeRelay([StoreUnavailable("kafka")])

    await _loop(relay).run_cycle()

    assert relay.purges == 1


async def test_the_loop_counts_its_consecutive_failures_and_the_first_success_resets_them() -> None:
    relay = FakeRelay([StoreUnavailable("x")] * 3)
    loop = _loop(relay)
    assert loop.consecutive_failures == 0

    for expected in (1, 2, 3):
        await loop.run_cycle()
        assert loop.consecutive_failures == expected

    await loop.run_cycle()  # the relay works again
    assert loop.consecutive_failures == 0


async def test_a_failed_purge_does_not_count_as_a_failed_cycle() -> None:
    relay = FakeRelay()
    relay.purge_error = StoreUnavailable("x")
    loop = _loop(relay)

    await loop.run_cycle()

    assert loop.consecutive_failures == 0
