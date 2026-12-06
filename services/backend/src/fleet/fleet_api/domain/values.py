"""Read-side values of Fleet Operations: simple, immutable, framework-free (domain-design.md 4)."""

import uuid
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class OperatorId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class Principal:
    """A verified operator. Use cases receive this, never a cookie or a header."""

    operator_id: OperatorId
    email: str
    role: str


@dataclass(frozen=True, slots=True)
class OperatorAccount:
    """A stored operator with the hash needed to check a password."""

    operator_id: OperatorId
    email: str
    password_hash: str
    role: str


@dataclass(frozen=True, slots=True)
class ZoneView:
    id: uuid.UUID
    name: str
    zone_type: str


@dataclass(frozen=True, slots=True)
class VehicleView:
    """Current state of one vehicle, as the dashboard shows it."""

    vehicle_id: uuid.UUID
    plate: str
    status: str
    lat: float
    lon: float
    speed_kmh: float | None
    last_seen_at: datetime
    stopped_since: datetime | None
    zone: ZoneView | None


@dataclass(frozen=True, slots=True)
class StoppedVehicleView:
    """A vehicle that has been stopped for a while; no coordinates, the zone says where."""

    vehicle_id: uuid.UUID
    plate: str
    stopped_since: datetime
    stopped_for_minutes: int
    zone: ZoneView | None


@dataclass(frozen=True, slots=True)
class AlertView:
    id: uuid.UUID
    alert_type: str
    severity: str
    vehicle_id: uuid.UUID
    plate: str
    zone: ZoneView | None
    triggered_at: datetime
    message: str


def normalize_email(email: str) -> str:
    """Emails are stored and compared in lower case."""
    return email.strip().lower()
