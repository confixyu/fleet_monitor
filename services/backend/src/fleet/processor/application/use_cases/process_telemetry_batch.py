"""Use case: persist a batch of telemetry points once each (RF-04)."""

from collections.abc import Sequence
from dataclasses import dataclass

from fleet.processor.application.ports import TelemetryHistory
from fleet.processor.domain.points import TelemetryPoint


@dataclass(frozen=True, slots=True)
class BatchSummary:
    inserted: int
    duplicates: int


@dataclass(frozen=True, slots=True)
class ProcessTelemetryBatch:
    """For now it only persists; vehicle tracking rules arrive with the next change."""

    history: TelemetryHistory

    async def execute(self, points: Sequence[TelemetryPoint]) -> BatchSummary:
        if not points:
            return BatchSummary(inserted=0, duplicates=0)
        inserted = await self.history.append_many(points)
        return BatchSummary(inserted=inserted, duplicates=len(points) - inserted)
