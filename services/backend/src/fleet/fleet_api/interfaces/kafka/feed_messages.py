"""Parsing of `vehicle-state-changed.v1` and `alert.v1` into read-side views.

Pydantic lives only in `interfaces`, so the parsing is here.

The models ignore fields they do not need and require the ones they use. A message that breaks
the contract raises `ContractViolation`; its reason names the problem, never the content.
"""

import uuid
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from fleet.fleet_api.domain.values import AlertView, VehicleView, ZoneView

# Bounds of the contracts (ADR-012).
MAX_SPEED_KMH = 300
MAX_PLATE_CHARS = 20
MAX_TEXT_CHARS = 300
MAX_REASON_ISSUES = 3
MAX_REASON_CHARS = 200


class ContractViolation(Exception):  # noqa: N818 - domain vocabulary
    """The message does not satisfy its contract. `reason` never contains its content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class _ZoneIn(_In):
    id: uuid.UUID
    name: str = Field(max_length=MAX_TEXT_CHARS)
    zone_type: Literal["critical", "restricted", "depot"]


class _PositionIn(_In):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class _StateChangedIn(_In):
    event_id: uuid.UUID
    vehicle_id: uuid.UUID
    plate: str = Field(max_length=MAX_PLATE_CHARS)
    status: Literal["moving", "stopped", "offline"]
    position: _PositionIn
    speed_kmh: float | None = Field(default=None, ge=0, le=MAX_SPEED_KMH)
    last_seen_at: AwareDatetime
    stopped_since: AwareDatetime | None = None
    zone: _ZoneIn | None = None


class _AlertIn(_In):
    alert_id: uuid.UUID
    alert_type: str = Field(max_length=MAX_TEXT_CHARS)
    severity: Literal["critical", "warning", "info"]
    vehicle_id: uuid.UUID
    plate: str = Field(max_length=MAX_PLATE_CHARS)
    zone: _ZoneIn | None = None
    triggered_at: AwareDatetime
    message: str = Field(max_length=MAX_TEXT_CHARS)


def _zone(zone: _ZoneIn | None) -> ZoneView | None:
    return None if zone is None else ZoneView(zone.id, zone.name, zone.zone_type)


def _reason(exc: ValidationError) -> str:
    # Field paths and error kinds only: `ValidationError.__str__` would echo the input values.
    issues = [f"{'.'.join(str(p) for p in err['loc'])} ({err['type']})" for err in exc.errors()]
    return ", ".join(issues[:MAX_REASON_ISSUES])[:MAX_REASON_CHARS]


def parse_state_changed(raw: bytes | None) -> tuple[uuid.UUID, VehicleView]:
    """The `event_id` and the vehicle state of a `vehicle-state-changed.v1` message."""
    try:
        message = _StateChangedIn.model_validate_json(raw or b"")
    except ValidationError as exc:
        raise ContractViolation(_reason(exc)) from None
    view = VehicleView(
        vehicle_id=message.vehicle_id,
        plate=message.plate,
        status=message.status,
        lat=message.position.lat,
        lon=message.position.lon,
        speed_kmh=message.speed_kmh,
        last_seen_at=message.last_seen_at,
        stopped_since=message.stopped_since,
        zone=_zone(message.zone),
    )
    return message.event_id, view


def parse_alert(raw: bytes | None) -> tuple[uuid.UUID, AlertView]:
    """The `alert_id` and the alert of an `alert.v1` message."""
    try:
        message = _AlertIn.model_validate_json(raw or b"")
    except ValidationError as exc:
        raise ContractViolation(_reason(exc)) from None
    view = AlertView(
        id=message.alert_id,
        alert_type=message.alert_type,
        severity=message.severity,
        vehicle_id=message.vehicle_id,
        plate=message.plate,
        zone=_zone(message.zone),
        triggered_at=message.triggered_at,
        message=message.message,
    )
    return message.alert_id, view
