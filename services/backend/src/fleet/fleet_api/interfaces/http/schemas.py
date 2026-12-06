"""HTTP contracts of `fleet_api` (Pydantic lives only in `interfaces`)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from fleet.fleet_api.domain.values import (
    AlertView,
    Principal,
    StoppedVehicleView,
    VehicleView,
    ZoneView,
)

MAX_EMAIL_CHARS = 254  # RFC 5321 limit of a mailbox
MAX_PASSWORD_CHARS = 256  # bounds the Argon2 input


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    email: str = Field(min_length=1, max_length=MAX_EMAIL_CHARS)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_CHARS)


class ZoneOut(BaseModel):
    id: uuid.UUID
    name: str
    zone_type: str


class VehicleOut(BaseModel):
    vehicle_id: uuid.UUID
    plate: str
    status: Literal["moving", "stopped", "offline"]
    lat: float
    lon: float
    speed_kmh: float | None
    last_seen_at: datetime
    stopped_since: datetime | None
    zone: ZoneOut | None


class StoppedVehicleOut(BaseModel):
    vehicle_id: uuid.UUID
    plate: str
    stopped_since: datetime
    stopped_for_minutes: int
    zone: ZoneOut | None


class AlertOut(BaseModel):
    id: uuid.UUID
    alert_type: str
    severity: str
    vehicle_id: uuid.UUID
    plate: str
    zone: ZoneOut | None
    triggered_at: datetime
    message: str


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str


class SnapshotOut(BaseModel):
    vehicles: list[VehicleOut]
    open_alerts: list[AlertOut]


class VehiclesUpdatedOut(BaseModel):
    vehicles: list[VehicleOut]


class HeartbeatOut(BaseModel):
    ts: datetime


def _zone(zone: ZoneView | None) -> ZoneOut | None:
    return None if zone is None else ZoneOut(id=zone.id, name=zone.name, zone_type=zone.zone_type)


def vehicle_out(view: VehicleView) -> VehicleOut:
    return VehicleOut(
        vehicle_id=view.vehicle_id,
        plate=view.plate,
        status=view.status,  # type: ignore[arg-type]  # validated by the model at runtime
        lat=view.lat,
        lon=view.lon,
        speed_kmh=view.speed_kmh,
        last_seen_at=view.last_seen_at,
        stopped_since=view.stopped_since,
        zone=_zone(view.zone),
    )


def stopped_vehicle_out(view: StoppedVehicleView) -> StoppedVehicleOut:
    return StoppedVehicleOut(
        vehicle_id=view.vehicle_id,
        plate=view.plate,
        stopped_since=view.stopped_since,
        stopped_for_minutes=view.stopped_for_minutes,
        zone=_zone(view.zone),
    )


def alert_out(view: AlertView) -> AlertOut:
    return AlertOut(
        id=view.id,
        alert_type=view.alert_type,
        severity=view.severity,
        vehicle_id=view.vehicle_id,
        plate=view.plate,
        zone=_zone(view.zone),
        triggered_at=view.triggered_at,
        message=view.message,
    )


def me_out(principal: Principal) -> MeOut:
    return MeOut(id=principal.operator_id.value, email=principal.email, role=principal.role)
