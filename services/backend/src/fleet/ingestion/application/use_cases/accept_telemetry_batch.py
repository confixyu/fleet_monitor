"""Use case: judge a batch (domain), attribute it and publish the accepted points (RF-02, RF-03)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from fleet.ingestion.application.ports import Clock, EventPublisher
from fleet.ingestion.domain.points import AcceptedTelemetryPoint, RawPoint, RejectedPoint
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.domain.values import DeviceId, ReceivedTime, VehicleId


@dataclass(frozen=True, slots=True)
class TelemetryBatch:
    """A batch already attributed to the vehicle and device proven by the token."""

    batch_id: uuid.UUID
    vehicle_id: VehicleId
    device_id: DeviceId
    points: Sequence[RawPoint]


@dataclass(frozen=True, slots=True)
class BatchResult:
    batch_id: uuid.UUID
    accepted: tuple[uuid.UUID, ...]
    rejected: tuple[RejectedPoint, ...]


@dataclass(frozen=True, slots=True)
class AcceptTelemetryBatch:
    publisher: EventPublisher
    clock: Clock
    policy: PointValidationPolicy

    async def execute(self, batch: TelemetryBatch) -> BatchResult:
        now = self.clock.now()
        verdict = self.policy.judge(batch.points, now)
        accepted = [
            AcceptedTelemetryPoint(
                point=point,
                vehicle_id=batch.vehicle_id,
                device_id=batch.device_id,
                batch_id=batch.batch_id,
                received_at=ReceivedTime(now),
            )
            for point in verdict.accepted
        ]
        await self.publisher.publish_many(accepted)
        return BatchResult(
            batch_id=batch.batch_id,
            accepted=tuple(a.point.event_id for a in accepted),
            rejected=verdict.rejected,
        )
