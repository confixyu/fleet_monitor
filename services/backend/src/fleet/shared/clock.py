"""Production clock. Domain and application depend on a `Clock` port, never on `datetime.now`."""

from datetime import UTC, datetime


class SystemClock:
    """Wall clock in UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)
