"""Translation from HTTP schemas to the use case command (the DTO does not know the command)."""

from fleet.ingestion.application.use_cases.accept_telemetry_batch import TelemetryBatch
from fleet.ingestion.domain.points import RawPoint
from fleet.ingestion.domain.values import DeviceId, VehicleId
from fleet.ingestion.interfaces.http.schemas import BatchIn


def to_command(batch: BatchIn, vehicle_id: VehicleId, device_id: DeviceId) -> TelemetryBatch:
    """Attribute the batch to the vehicle and device proven by the token."""
    return TelemetryBatch(
        batch_id=batch.batch_id,
        vehicle_id=vehicle_id,
        device_id=device_id,
        points=tuple(RawPoint(**p.model_dump()) for p in batch.points),
    )
