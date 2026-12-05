"""In-memory `TelemetryHistory` for tests: deduplicates like the database does."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from fleet.processor.domain.errors import HistoryRejected, HistoryUnavailable
from fleet.processor.domain.points import TelemetryPoint


class InMemoryTelemetryHistory:
    """Keeps one point per (`vehicle_id`, `recorded_at`); can fail like an unreachable database."""

    def __init__(self, *, failures: int = 0) -> None:
        self.rows: dict[tuple[uuid.UUID, datetime], TelemetryPoint] = {}
        self.calls = 0
        self._failures = failures
        self._rejection: str | None = None

    def fail_next(self, times: int) -> None:
        self._failures = times

    def reject_with(self, sqlstate: str) -> None:
        """From now on every batch is refused for good, like a persistent data error."""
        self._rejection = sqlstate

    def accept_again(self) -> None:
        self._rejection = None

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        self.calls += 1
        if self._rejection is not None:
            raise HistoryRejected(self._rejection)
        if self._failures > 0:
            self._failures -= 1
            raise HistoryUnavailable("database did not answer")
        inserted = 0
        for point in points:
            key = (point.vehicle_id.value, point.recorded_at.value)
            if key not in self.rows:
                self.rows[key] = point
                inserted += 1
        return inserted
