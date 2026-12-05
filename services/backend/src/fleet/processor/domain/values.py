"""Value objects of the Fleet Tracking context (processor)."""

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

LAT_LIMIT = 90.0
LON_LIMIT = 180.0
EARTH_RADIUS_M = 6_371_000.0
PLATE_MAX_LENGTH = 20  # the contracts cap `plate` at 20 characters
# Fixed namespace of the deterministic identifiers (uuid5): never change it, or reprocessing
# would stop producing the identifiers already stored and published.
FLEET_NAMESPACE = uuid.UUID("5d3f6a0e-8c1b-4d57-9a64-2f0b7c9e1a33")


class InvalidValue(ValueError):  # noqa: N818 - domain vocabulary
    """A value object was built from data that breaks its invariant."""


def _require_aware_utc(moment: datetime, name: str) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise InvalidValue(f"{name} must be timezone-aware")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class VehicleId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class DeviceId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class EventTime:
    """Device clock time of a reading (`recorded_at`), stored in UTC."""

    value: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_aware_utc(self.value, "event time"))


@dataclass(frozen=True, slots=True)
class ReceivedTime:
    """Server time at which ingestion received the reading (`received_at`), stored in UTC."""

    value: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _require_aware_utc(self.value, "received time"))


@dataclass(frozen=True, slots=True)
class GeoPoint:
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.lat) and math.isfinite(self.lon)):
            raise InvalidValue("coordinates must be finite")
        if abs(self.lat) > LAT_LIMIT or abs(self.lon) > LON_LIMIT:
            raise InvalidValue("coordinates out of range")

    def distance_to(self, other: "GeoPoint") -> float:
        """Great-circle distance to `other` in meters (haversine)."""
        lat1, lat2 = math.radians(self.lat), math.radians(other.lat)
        d_lat = lat2 - lat1
        d_lon = math.radians(other.lon - self.lon)
        a = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2
        return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


class VehicleStatus(StrEnum):
    MOVING = "moving"
    STOPPED = "stopped"
    OFFLINE = "offline"


_ZONE_SEVERITY = {"critical": 3, "restricted": 2, "depot": 1}


class ZoneType(StrEnum):
    CRITICAL = "critical"
    RESTRICTED = "restricted"
    DEPOT = "depot"

    @property
    def severity(self) -> int:
        """Higher wins when a point falls in several zones."""
        return _ZONE_SEVERITY[self.value]


@dataclass(frozen=True, slots=True)
class ZoneId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class ZoneRef:
    """The zone a vehicle is in, as the tracking context needs it (no geometry)."""

    id: ZoneId
    name: str
    type: ZoneType

    @staticmethod
    def most_severe(candidates: Sequence["ZoneRef"]) -> "ZoneRef | None":
        """The most severe candidate; ties break by id so the result does not depend on order."""
        return min(
            candidates,
            key=lambda zone: (-zone.type.severity, zone.id.value.int),
            default=None,
        )


@dataclass(frozen=True, slots=True)
class Plate:
    value: str

    def __post_init__(self) -> None:
        trimmed = self.value.strip()
        if not trimmed or len(trimmed) > PLATE_MAX_LENGTH:
            raise InvalidValue("plate must have between 1 and 20 characters")
        object.__setattr__(self, "value", trimmed)


class AlertType(StrEnum):
    PROLONGED_STOP_IN_CRITICAL_ZONE = "PROLONGED_STOP_IN_CRITICAL_ZONE"


class AlertSeverity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True, slots=True)
class StopId:
    value: uuid.UUID

    @classmethod
    def derive(cls, vehicle_id: VehicleId, started_at: EventTime) -> "StopId":
        """Same vehicle and start give the same id, so a reprocessed batch repeats it."""
        name = f"{vehicle_id.value}:{started_at.value.isoformat()}"
        return cls(uuid.uuid5(FLEET_NAMESPACE, name))


@dataclass(frozen=True, slots=True)
class AlertId:
    value: uuid.UUID

    @classmethod
    def derive(cls, stop_id: StopId, alert_type: AlertType) -> "AlertId":
        return cls(uuid.uuid5(FLEET_NAMESPACE, f"{stop_id.value}:{alert_type.value}"))


@dataclass(frozen=True, slots=True)
class StateEventId:
    """Identifier of a `VehicleStateChanged`: the same state of the same vehicle repeats it."""

    value: uuid.UUID

    @classmethod
    def derive(
        cls,
        vehicle_id: VehicleId,
        last_seen_at: EventTime,
        status: VehicleStatus,
        zone: ZoneRef | None,
    ) -> "StateEventId":
        zone_id = zone.id.value if zone else None
        name = f"{vehicle_id.value}:{last_seen_at.value.isoformat()}:{status.value}:{zone_id}"
        return cls(uuid.uuid5(FLEET_NAMESPACE, name))
