"""Value objects of the Fleet Tracking context (processor)."""

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

LAT_LIMIT = 90.0
LON_LIMIT = 180.0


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
