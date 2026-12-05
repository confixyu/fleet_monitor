"""In-memory `Clock` for tests."""

from datetime import UTC, datetime, timedelta


class FixedClock:
    """A clock that returns a fixed instant until it is moved."""

    def __init__(self, now: datetime) -> None:
        if now.tzinfo is None:
            raise ValueError("FixedClock needs a timezone-aware datetime")
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
