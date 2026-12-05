"""Builders shared by the Fleet Tracking tests."""

import uuid
from datetime import UTC, datetime, timedelta

from fleet.processor.domain.alert_policy import ProlongedStopInCriticalZone
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.stop_rules import StopDetectionRules
from fleet.processor.domain.tracking import TrackingConfig, VehicleTracking
from fleet.processor.domain.values import (
    DeviceId,
    EventTime,
    GeoPoint,
    Plate,
    ReceivedTime,
    VehicleId,
    ZoneId,
    ZoneRef,
    ZoneType,
)

T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
HERE = GeoPoint(4.65, -74.08)
METERS_PER_DEGREE_LAT = 111_195.0

CONFIG = TrackingConfig(
    rules=StopDetectionRules(),
    live_threshold=timedelta(seconds=120),
    offline_after=timedelta(minutes=5),
)
POLICY = ProlongedStopInCriticalZone(alert_after=timedelta(minutes=20))
POLICIES = [POLICY]
CRITICAL = ZoneRef(ZoneId(uuid.UUID(int=101)), "North Port", ZoneType.CRITICAL)
DEPOT = ZoneRef(ZoneId(uuid.UUID(int=102)), "Depot", ZoneType.DEPOT)


def vehicle_id(number: int = 1) -> VehicleId:
    return VehicleId(uuid.UUID(int=number))


def new_tracking(number: int = 1) -> VehicleTracking:
    return VehicleTracking.initial(vehicle_id(number), Plate(f"ABC{number:03d}"))


def north_of(point: GeoPoint, meters: float) -> GeoPoint:
    return GeoPoint(point.lat + meters / METERS_PER_DEGREE_LAT, point.lon)


def make_point(  # noqa: PLR0913 - a test builder with sensible defaults
    seconds: float = 0,
    *,
    vehicle: int = 1,
    speed: float | None = 30.0,
    offset_m: float = 0.0,
    accuracy: float | None = 5.0,
    delay_s: float = 2.0,
) -> TelemetryPoint:
    """A point `seconds` after T0, received `delay_s` later (live by default)."""
    recorded = T0 + timedelta(seconds=seconds)
    return TelemetryPoint(
        event_id=uuid.uuid4(),
        vehicle_id=vehicle_id(vehicle),
        device_id=DeviceId(uuid.UUID(int=1000 + vehicle)),
        recorded_at=EventTime(recorded),
        received_at=ReceivedTime(recorded + timedelta(seconds=delay_s)),
        position=north_of(HERE, offset_m),
        accuracy_m=accuracy,
        speed_kmh=speed,
    )


def stopped_critical_points(count_minutes: float = 21.0) -> list[TelemetryPoint]:
    """Slow points every 30 s for `count_minutes`, all live: a stop in a critical zone."""
    steps = int(count_minutes * 2) + 1
    return [make_point(30 * step, speed=1.0) for step in range(steps)]
