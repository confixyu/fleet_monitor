"""What the tools return: only the fields the model needs, no coordinates (control A1)."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ZoneRef:
    name: str
    zone_type: str


@dataclass(frozen=True, slots=True)
class StoppedVehicle:
    plate: str
    stopped_for_minutes: int
    zone: ZoneRef | None


@dataclass(frozen=True, slots=True)
class VehicleStatus:
    plate: str
    status: str
    speed_kmh: float | None
    last_seen_at: datetime
    stopped_since: datetime | None
    zone: ZoneRef | None


@dataclass(frozen=True, slots=True)
class ActiveAlert:
    plate: str
    severity: str
    alert_type: str
    triggered_at: datetime
    zone: ZoneRef | None
