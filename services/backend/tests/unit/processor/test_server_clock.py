"""ServerClock hands the use cases the server time as a value object."""

from datetime import UTC, datetime

import pytest

from fleet.processor.domain.values import InvalidValue, ReceivedTime
from fleet.processor.infrastructure.server_clock import ServerClock
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit


def test_now_is_a_received_time() -> None:
    assert ServerClock(FixedClock(T0)).now() == ReceivedTime(T0)


def test_a_naive_instant_is_refused() -> None:
    class NaiveClock:
        def now(self) -> datetime:
            return datetime(2026, 12, 5, 15, 0, tzinfo=UTC).replace(tzinfo=None)

    with pytest.raises(InvalidValue):
        ServerClock(NaiveClock()).now()
