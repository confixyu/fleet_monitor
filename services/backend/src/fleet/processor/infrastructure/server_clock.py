"""The processor `Clock`: wall-clock time as the server time value object."""

from datetime import datetime
from typing import Protocol

from fleet.processor.domain.values import ReceivedTime


class WallClock(Protocol):
    def now(self) -> datetime: ...


class ServerClock:
    """Adapts a timezone-aware wall clock (for example `fleet.shared.clock.SystemClock`)."""

    def __init__(self, wall_clock: WallClock) -> None:
        self._wall_clock = wall_clock

    def now(self) -> ReceivedTime:
        return ReceivedTime(self._wall_clock.now())
