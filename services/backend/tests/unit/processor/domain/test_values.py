"""Value objects of Fleet Tracking: validation, severity, deterministic identifiers."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from fleet.processor.domain.stop_rules import StopDetectionRules
from fleet.processor.domain.values import (
    AlertId,
    AlertType,
    EventTime,
    GeoPoint,
    InvalidValue,
    Plate,
    StopId,
    VehicleId,
    VehicleStatus,
    ZoneId,
    ZoneRef,
    ZoneType,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
VEHICLE = VehicleId(uuid.UUID(int=1))


def _zone(number: int, zone_type: ZoneType) -> ZoneRef:
    return ZoneRef(ZoneId(uuid.UUID(int=number)), f"zone-{number}", zone_type)


def test_vehicle_status_uses_the_contract_names() -> None:
    assert {status.value for status in VehicleStatus} == {"moving", "stopped", "offline"}


def test_zone_severity_orders_critical_over_restricted_over_depot() -> None:
    assert ZoneType.CRITICAL.severity > ZoneType.RESTRICTED.severity > ZoneType.DEPOT.severity


def test_most_severe_zone_wins() -> None:
    depot, critical, restricted = (
        _zone(1, ZoneType.DEPOT),
        _zone(2, ZoneType.CRITICAL),
        _zone(3, ZoneType.RESTRICTED),
    )

    assert ZoneRef.most_severe([depot, critical, restricted]) == critical


def test_most_severe_of_nothing_is_none() -> None:
    assert ZoneRef.most_severe([]) is None


def test_most_severe_is_independent_of_the_order_on_a_tie() -> None:
    first, second = _zone(1, ZoneType.CRITICAL), _zone(2, ZoneType.CRITICAL)

    assert ZoneRef.most_severe([first, second]) == ZoneRef.most_severe([second, first])


def test_plate_is_trimmed_and_bounded() -> None:
    assert Plate("  ABC123 ").value == "ABC123"
    with pytest.raises(InvalidValue):
        Plate("   ")
    with pytest.raises(InvalidValue):
        Plate("X" * 21)


def test_distance_between_points_is_in_meters() -> None:
    here = GeoPoint(4.65, -74.08)
    north_100_m = GeoPoint(4.65 + 100 / 111_195, -74.08)

    assert here.distance_to(north_100_m) == pytest.approx(100, abs=0.5)
    assert here.distance_to(here) == 0


def test_stop_id_is_deterministic_per_vehicle_and_start() -> None:
    started = EventTime(T0)

    assert StopId.derive(VEHICLE, started) == StopId.derive(VEHICLE, EventTime(T0))
    assert StopId.derive(VEHICLE, started) != StopId.derive(VEHICLE, EventTime(T0 + timedelta(1)))
    assert StopId.derive(VEHICLE, started) != StopId.derive(VehicleId(uuid.UUID(int=2)), started)


def test_alert_id_is_deterministic_per_stop_and_type() -> None:
    stop = StopId.derive(VEHICLE, EventTime(T0))
    kind = AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE

    assert AlertId.derive(stop, kind) == AlertId.derive(stop, kind)
    assert AlertId.derive(stop, kind) != AlertId.derive(StopId(uuid.UUID(int=9)), kind)


def test_default_rules_match_the_documented_thresholds() -> None:
    rules = StopDetectionRules()

    assert (rules.speed_kmh, rules.radius_m, rules.min_seconds) == (3, 30, 60)
    assert (rules.exit_speed_kmh, rules.exit_radius_m) == (5, 50)


@pytest.mark.parametrize(
    "overrides",
    [
        {"speed_kmh": 0},
        {"radius_m": -1},
        {"min_seconds": 0},
        {"exit_speed_kmh": 2},  # below the entry speed: no hysteresis
        {"exit_radius_m": 20},  # below the entry radius: no hysteresis
    ],
)
def test_rules_reject_invalid_thresholds(overrides: dict[str, float]) -> None:
    with pytest.raises(InvalidValue):
        StopDetectionRules(**overrides)
