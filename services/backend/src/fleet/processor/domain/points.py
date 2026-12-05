"""The telemetry point as the processor sees it once it left the bus."""

import uuid
from dataclasses import dataclass

from fleet.processor.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId


@dataclass(frozen=True, slots=True)
class TelemetryPoint:
    """One reading of one vehicle. Identity for deduplication: (`vehicle_id`, `recorded_at`)."""

    event_id: uuid.UUID
    vehicle_id: VehicleId
    device_id: DeviceId
    recorded_at: EventTime
    received_at: ReceivedTime
    position: GeoPoint
    accuracy_m: float | None = None
    speed_kmh: float | None = None
    heading_deg: float | None = None
    battery_pct: int | None = None
