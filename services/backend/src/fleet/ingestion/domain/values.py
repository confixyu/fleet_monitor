"""Value objects of the ingestion context."""

import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

LAT_LIMIT = 90.0
LON_LIMIT = 180.0


class InvalidValue(ValueError):  # noqa: N818 - domain vocabulary
    """A value object was built from data that breaks its invariant."""


@dataclass(frozen=True, slots=True)
class VehicleId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class DeviceId:
    value: uuid.UUID


@dataclass(frozen=True, slots=True)
class EventTime:
    """Device clock time of a reading (`recorded_at`). Always timezone-aware, stored in UTC."""

    value: datetime

    def __post_init__(self) -> None:
        if self.value.tzinfo is None or self.value.utcoffset() is None:
            raise InvalidValue("event time must be timezone-aware")
        object.__setattr__(self, "value", self.value.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class ReceivedTime:
    """Server clock time at which a point was received (`received_at`), always UTC."""

    value: datetime

    def __post_init__(self) -> None:
        if self.value.tzinfo is None or self.value.utcoffset() is None:
            raise InvalidValue("received time must be timezone-aware")
        object.__setattr__(self, "value", self.value.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class GeoPoint:
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.lat) and math.isfinite(self.lon)):
            raise InvalidValue("coordinates must be finite")
        if abs(self.lat) > LAT_LIMIT or abs(self.lon) > LON_LIMIT:
            raise InvalidValue("coordinates out of range")
