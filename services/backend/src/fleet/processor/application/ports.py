"""Ports of the processor use cases (defined by the consumer, small by design)."""

from collections.abc import Sequence
from typing import Protocol

from fleet.processor.domain.points import TelemetryPoint


class TelemetryHistory(Protocol):
    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        """Persist the points once each and return how many were new.

        A point with the same `vehicle_id` and `recorded_at` as a stored one is ignored.
        Raises `HistoryUnavailable` when the store cannot be reached.
        """
        ...
