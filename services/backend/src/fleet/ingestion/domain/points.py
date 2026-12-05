"""Telemetry points as they move through ingestion: raw, validated, accepted, rejected."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from fleet.ingestion.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId


class RejectionReason(StrEnum):
    OUT_OF_RANGE = "out_of_range"
    FUTURE_TIMESTAMP = "future_timestamp"
    TOO_OLD = "too_old"
    INVALID_FORMAT = "invalid_format"


@dataclass(frozen=True, slots=True)
class RawPoint:
    """A point as received: structurally parsed but not yet judged by the domain."""

    event_id: uuid.UUID
    recorded_at: datetime
    lat: float
    lon: float
    accuracy_m: float | None = None
    speed_kmh: float | None = None
    heading_deg: float | None = None
    battery_pct: int | None = None


@dataclass(frozen=True, slots=True)
class TelemetryPoint:
    """A point that passed every validation rule."""

    event_id: uuid.UUID
    recorded_at: EventTime
    position: GeoPoint
    accuracy_m: float | None = None
    speed_kmh: float | None = None
    heading_deg: float | None = None
    battery_pct: int | None = None


@dataclass(frozen=True, slots=True)
class RejectedPoint:
    event_id: uuid.UUID
    reason: RejectionReason


@dataclass(frozen=True, slots=True)
class AcceptedTelemetryPoint:
    """A validated point attributed to the vehicle and device proven by the token."""

    point: TelemetryPoint
    vehicle_id: VehicleId
    device_id: DeviceId
    batch_id: uuid.UUID
    received_at: ReceivedTime
