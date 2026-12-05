"""Deserializer of `telemetry-point.v1` messages (Pydantic lives only in `interfaces`)."""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from pydantic_core import ErrorDetails

from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId

# Bounds of the `telemetry-point.v1` contract (ADR-012).
MAX_ACCURACY_M = 10_000
MAX_SPEED_KMH = 300
MAX_BATTERY_PCT = 100
FULL_TURN_DEG = 360
# A reason is read by people in a log line: keep it short whatever the message looked like.
MAX_REASON_CHARS = 200
MAX_REASON_ISSUES = 3


class ContractViolation(Exception):  # noqa: N818 - domain vocabulary
    """The message does not satisfy `telemetry-point.v1`. `reason` never contains its content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class _PositionIn(_Strict):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=MAX_ACCURACY_M)


class _PointIn(_Strict):
    event_id: uuid.UUID
    schema_version: Literal[1]
    vehicle_id: uuid.UUID
    device_id: uuid.UUID
    batch_id: uuid.UUID
    recorded_at: AwareDatetime
    received_at: AwareDatetime
    position: _PositionIn
    speed_kmh: float | None = Field(default=None, ge=0, le=MAX_SPEED_KMH)
    heading_deg: float | None = Field(default=None, ge=0, lt=FULL_TURN_DEG)
    battery_pct: int | None = Field(default=None, ge=0, le=MAX_BATTERY_PCT)


EXTRA_FIELD_MARKER = "<extra-field>"


def _path(issue: ErrorDetails) -> str:
    parts = [str(part) for part in issue["loc"]]
    if issue["type"] == "extra_forbidden" and parts:
        # The last part is a name the producer chose: it must not reach the log or the DLQ header.
        parts[-1] = EXTRA_FIELD_MARKER
    return ".".join(parts) or "$"


def _reason(error: ValidationError) -> str:
    # Only the field path and the error kind: pydantic's messages quote the offending input.
    issues = [
        f"{_path(issue)}:{issue['type']}"
        for issue in error.errors(include_input=False)[:MAX_REASON_ISSUES]
    ]
    return ("contract violation: " + ", ".join(issues))[:MAX_REASON_CHARS]


def deserialize_point(value: bytes | None) -> TelemetryPoint:
    """Parse a message value or raise `ContractViolation`."""
    if value is None:
        raise ContractViolation("empty message")
    try:
        message = _PointIn.model_validate_json(value)
    except ValidationError as exc:
        raise ContractViolation(_reason(exc)) from None
    return _to_domain(message)


def _to_domain(message: _PointIn) -> TelemetryPoint:
    position = message.position
    return TelemetryPoint(
        event_id=message.event_id,
        vehicle_id=VehicleId(message.vehicle_id),
        device_id=DeviceId(message.device_id),
        recorded_at=EventTime(message.recorded_at),
        received_at=ReceivedTime(message.received_at),
        position=GeoPoint(position.lat, position.lon),
        accuracy_m=position.accuracy_m,
        speed_kmh=message.speed_kmh,
        heading_deg=message.heading_deg,
        battery_pct=message.battery_pct,
    )
