"""VehicleTracking.apply: monotonic state (I1), stops with hysteresis (I2, I5), zones."""

from datetime import timedelta

import pytest

from fleet.processor.domain.classification import PointClass
from fleet.processor.domain.errors import InconsistentTracking
from fleet.processor.domain.events import (
    DomainEvent,
    StopEnded,
    StopStarted,
    VehicleStateChanged,
)
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.stop_rules import StopDetectionRules
from fleet.processor.domain.tracking import (
    Observation,
    OpenStop,
    StopCandidate,
    TrackingConfig,
    VehicleTracking,
)
from fleet.processor.domain.values import (
    EventTime,
    InvalidValue,
    ReceivedTime,
    StateEventId,
    StopId,
    VehicleStatus,
    ZoneId,
    ZoneRef,
    ZoneType,
)
from tests.support.tracking import (
    CONFIG,
    CRITICAL,
    DEPOT,
    HERE,
    POLICIES,
    T0,
    make_point,
    new_tracking,
    vehicle_id,
)

pytestmark = pytest.mark.unit


def _apply(tracking: VehicleTracking, point: TelemetryPoint, *zones: ZoneRef) -> list[DomainEvent]:
    return tracking.apply(point, zones, CONFIG, POLICIES).events


def _slow(seconds: float, **kwargs: float | None) -> TelemetryPoint:
    return make_point(seconds, speed=1.0, **kwargs)  # type: ignore[arg-type]


def _stop_at_90_seconds() -> VehicleTracking:
    tracking = new_tracking()
    for seconds in (0, 30, 60, 90):
        _apply(tracking, _slow(seconds, offset_m=5))
    return tracking


def _kinds(events: list[DomainEvent]) -> list[type]:
    return [type(event) for event in events]


# --- I1: monotonic state -----------------------------------------------------------------


def test_a_late_point_changes_nothing_and_emits_nothing() -> None:
    tracking = new_tracking()
    _apply(tracking, make_point(300, offset_m=0))
    before = (tracking.status, tracking.last_location, tracking.last_seen_at)

    events = _apply(tracking, make_point(0, offset_m=500))

    assert events == []
    assert (tracking.status, tracking.last_location, tracking.last_seen_at) == before


def test_a_point_equal_to_last_seen_is_late() -> None:
    tracking = new_tracking()
    _apply(tracking, make_point(10))

    assert _apply(tracking, make_point(10)) == []


def test_out_of_order_points_end_in_the_latest_state_when_applied_sorted() -> None:
    tracking = new_tracking()
    points = [make_point(120), make_point(0), make_point(60)]

    for point in sorted(points, key=lambda p: p.recorded_at.value):
        _apply(tracking, point)

    assert tracking.last_seen_at == EventTime(T0 + timedelta(seconds=120))


def test_applying_the_same_point_twice_equals_applying_it_once() -> None:
    once, twice = new_tracking(), new_tracking()
    point = make_point(10, offset_m=3)

    _apply(once, point)
    _apply(twice, point)
    second = _apply(twice, point)

    assert second == []
    assert once == twice


def test_the_first_point_moves_the_vehicle_and_reports_no_previous_status() -> None:
    tracking = new_tracking()

    [event] = _apply(tracking, make_point(0, speed=40))

    assert isinstance(event, VehicleStateChanged)
    assert (event.status, event.previous_status) == (VehicleStatus.MOVING, None)
    assert tracking.status is VehicleStatus.MOVING


# --- I5 / I2: stops with hysteresis ---------------------------------------------------------


def test_a_stop_is_confirmed_after_more_than_60_seconds_inside_the_radius() -> None:
    tracking = new_tracking()
    all_events: list[DomainEvent] = []
    for seconds in (0, 30, 60, 90):
        all_events += _apply(tracking, _slow(seconds, offset_m=5))

    assert tracking.status is VehicleStatus.STOPPED
    assert tracking.open_stop is not None
    assert tracking.open_stop.started_at == EventTime(T0)  # first slow point
    [started] = [event for event in all_events if isinstance(event, StopStarted)]
    assert started.started_at == EventTime(T0)


def test_exactly_60_seconds_is_not_enough() -> None:
    tracking = new_tracking()
    for seconds in (0, 30, 60):
        _apply(tracking, _slow(seconds))

    assert tracking.status is VehicleStatus.MOVING
    assert tracking.open_stop is None


def test_a_brief_pause_never_becomes_a_stop() -> None:
    tracking = new_tracking()
    events: list[DomainEvent] = []
    for seconds in (0, 20, 40):
        events += _apply(tracking, _slow(seconds))
    events += _apply(tracking, make_point(50, speed=30))
    events += _apply(tracking, make_point(200, speed=30))

    assert tracking.status is VehicleStatus.MOVING
    assert not any(isinstance(event, StopStarted | StopEnded) for event in events)


def test_drifting_out_of_the_radius_restarts_the_candidate() -> None:
    tracking = new_tracking()
    _apply(tracking, _slow(0))
    _apply(tracking, _slow(40, offset_m=45))  # slow but 45 m away: new candidate
    _apply(tracking, _slow(90, offset_m=45))

    assert tracking.status is VehicleStatus.MOVING  # only 50 s since the new anchor


def test_gps_noise_does_not_end_the_stop() -> None:
    tracking = _stop_at_90_seconds()

    events = _apply(tracking, make_point(120, speed=4.0, offset_m=40))

    assert tracking.status is VehicleStatus.STOPPED
    assert not any(isinstance(event, StopEnded) for event in events)


def test_a_stop_ends_at_5_kmh_with_the_time_of_that_point() -> None:
    tracking = _stop_at_90_seconds()
    stop = tracking.open_stop
    assert stop is not None

    events = _apply(tracking, make_point(150, speed=8.0, offset_m=5))

    [ended] = [event for event in events if isinstance(event, StopEnded)]
    assert ended.stop_id == stop.id
    assert ended.ended_at == EventTime(T0 + timedelta(seconds=150))
    assert tracking.status is VehicleStatus.MOVING
    assert tracking.open_stop is None


def test_a_stop_ends_when_the_vehicle_moves_more_than_50_meters_away() -> None:
    tracking = _stop_at_90_seconds()

    events = _apply(tracking, _slow(120, offset_m=70))

    assert any(isinstance(event, StopEnded) for event in events)
    assert tracking.status is VehicleStatus.MOVING


def test_a_stop_and_its_end_leave_nothing_open() -> None:
    tracking = _stop_at_90_seconds()
    _apply(tracking, make_point(150, speed=40, offset_m=200))

    assert tracking.open_stop is None


def test_a_vehicle_never_has_two_open_stops() -> None:
    tracking = _stop_at_90_seconds()
    first = tracking.open_stop
    events: list[DomainEvent] = []
    for seconds in (120, 150, 180):
        events += _apply(tracking, _slow(seconds, offset_m=5))

    assert tracking.open_stop is first
    assert not any(isinstance(event, StopStarted) for event in events)


def test_a_new_stop_after_leaving_gets_a_different_identifier() -> None:
    tracking = _stop_at_90_seconds()
    first = tracking.open_stop
    assert first is not None
    _apply(tracking, make_point(100, speed=40, offset_m=300))
    for seconds in (200, 230, 260, 290):
        _apply(tracking, _slow(seconds, offset_m=300))

    assert tracking.open_stop is not None
    assert tracking.open_stop.id != first.id


def test_bad_accuracy_does_not_move_the_anchor() -> None:
    tracking = new_tracking()
    _apply(tracking, _slow(0))
    anchor = tracking.candidate.anchor if tracking.candidate else None

    _apply(tracking, _slow(30, offset_m=200, accuracy=150))

    assert tracking.candidate is not None
    assert tracking.candidate.anchor == anchor == HERE


def test_a_bad_accuracy_point_far_away_does_not_end_a_stop() -> None:
    tracking = _stop_at_90_seconds()

    _apply(tracking, _slow(120, offset_m=500, accuracy=150))

    assert tracking.status is VehicleStatus.STOPPED


def test_an_unknown_speed_never_starts_a_stop() -> None:
    tracking = new_tracking()
    for seconds in (0, 30, 60, 90, 120):
        _apply(tracking, make_point(seconds, speed=None))

    assert tracking.status is VehicleStatus.MOVING


# --- zones --------------------------------------------------------------------------------


def test_the_current_zone_is_the_zone_of_the_last_point() -> None:
    tracking = new_tracking()

    [event] = _apply(tracking, make_point(0), CRITICAL)

    assert tracking.current_zone == CRITICAL
    assert isinstance(event, VehicleStateChanged)
    assert event.zone == CRITICAL


def test_overlapping_zones_resolve_to_the_most_severe() -> None:
    tracking = new_tracking()

    _apply(tracking, make_point(0), DEPOT, CRITICAL)

    assert tracking.current_zone == CRITICAL


def test_leaving_every_zone_clears_the_current_zone() -> None:
    tracking = new_tracking()
    _apply(tracking, make_point(0), CRITICAL)

    _apply(tracking, make_point(10))

    assert tracking.current_zone is None


def test_the_stop_records_the_zone_where_it_started() -> None:
    tracking = new_tracking()
    for seconds in (0, 30, 60, 90):
        _apply(tracking, _slow(seconds), CRITICAL)

    assert tracking.open_stop is not None
    assert tracking.open_stop.zone == CRITICAL


def test_a_zone_change_is_part_of_the_state_event() -> None:
    tracking = new_tracking()
    other = ZoneRef(ZoneId(CRITICAL.id.value.__class__(int=7)), "Other", ZoneType.RESTRICTED)
    [first] = _apply(tracking, make_point(0), CRITICAL)
    [second] = _apply(tracking, make_point(10), other)

    assert isinstance(first, VehicleStateChanged)
    assert isinstance(second, VehicleStateChanged)
    assert (first.zone, second.zone) == (CRITICAL, other)
    assert first.event_id != second.event_id
    expected = StateEventId.derive(tracking.vehicle_id, second.last_seen_at, second.status, other)
    assert second.event_id == expected


def test_state_events_are_reproducible() -> None:
    first, second = new_tracking(), new_tracking()
    point = make_point(0)

    assert _apply(first, point, CRITICAL) == _apply(second, point, CRITICAL)


# --- thresholds of the hysteresis, exactly at their edges ---------------------------------------


def _stop_candidate_after(first: TelemetryPoint, second: TelemetryPoint) -> VehicleTracking:
    """A vehicle that saw `first` and then `second` (the second 30 s after the first)."""
    tracking = new_tracking()
    _apply(tracking, first)
    _apply(tracking, second)
    return tracking


@pytest.mark.parametrize(("speed", "is_candidate"), [(2.99, True), (3.0, False)])
def test_a_stop_candidate_needs_a_speed_below_3_kmh(speed: float, is_candidate: bool) -> None:
    tracking = new_tracking()

    _apply(tracking, make_point(0, speed=speed))

    assert (tracking.candidate is not None) is is_candidate


@pytest.mark.parametrize(("offset_m", "stays"), [(29.9, True), (30.1, False)])
def test_the_candidate_radius_is_30_meters(offset_m: float, stays: bool) -> None:
    tracking = _stop_candidate_after(_slow(0), _slow(30, offset_m=offset_m))

    assert tracking.candidate is not None
    assert (tracking.candidate.since == EventTime(T0)) is stays


@pytest.mark.parametrize(("speed", "ends"), [(4.99, False), (5.0, True)])
def test_a_stop_ends_exactly_at_5_kmh(speed: float, ends: bool) -> None:
    tracking = _stop_at_90_seconds()

    events = _apply(tracking, make_point(120, speed=speed, offset_m=5))

    assert any(isinstance(event, StopEnded) for event in events) is ends


@pytest.mark.parametrize(("offset_m", "ends"), [(49.9, False), (50.5, True)])
def test_a_stop_ends_beyond_50_meters_from_its_anchor(offset_m: float, ends: bool) -> None:
    tracking = _stop_at_90_seconds()  # the anchor is the first slow point (offset 5 m)

    events = _apply(tracking, _slow(120, offset_m=5 + offset_m))

    assert any(isinstance(event, StopEnded) for event in events) is ends


# --- the outcome of a point -------------------------------------------------------------------


def test_apply_reports_how_the_point_was_classified() -> None:
    tracking = new_tracking()

    live = tracking.apply(make_point(100), [], CONFIG, POLICIES)
    deferred = tracking.apply(make_point(200, delay_s=600), [], CONFIG, POLICIES)
    late = tracking.apply(make_point(50), [], CONFIG, POLICIES)

    assert [o.kind for o in (live, deferred, late)] == [
        PointClass.LIVE,
        PointClass.DEFERRED,
        PointClass.LATE,
    ]
    assert [o.applied for o in (live, deferred, late)] == [True, True, False]
    assert late.events == []


# --- a stored aggregate comes back only through `restore`, and only if it is valid ----------------


def _observation(status: VehicleStatus = VehicleStatus.MOVING) -> Observation:
    return Observation(
        status=status,
        location=HERE,
        seen_at=EventTime(T0 + timedelta(minutes=5)),
        received_at=ReceivedTime(T0 + timedelta(minutes=5)),
        speed_kmh=0.0,
        zone=None,
    )


def _stop(started: float = 0) -> OpenStop:
    started_at = EventTime(T0 + timedelta(seconds=started))
    return OpenStop(StopId.derive(vehicle_id(), started_at), HERE, started_at, None)


def _candidate(since: float = 0) -> StopCandidate:
    return StopCandidate(HERE, EventTime(T0 + timedelta(seconds=since)))


def _restore(
    observation: Observation, candidate: StopCandidate | None, stop: OpenStop | None
) -> VehicleTracking:
    return VehicleTracking.restore(vehicle_id(), new_tracking().plate, observation, candidate, stop)


def test_a_valid_stored_aggregate_is_restored_as_it_was() -> None:
    tracking = _restore(_observation(VehicleStatus.STOPPED), None, _stop())

    assert tracking.status is VehicleStatus.STOPPED
    assert tracking.stopped_since == EventTime(T0)
    assert tracking.open_stop == _stop()


def test_an_offline_vehicle_keeps_its_open_stop() -> None:
    tracking = _restore(_observation(VehicleStatus.OFFLINE), None, _stop())

    assert tracking.stopped_since is None
    assert tracking.open_stop is not None


@pytest.mark.parametrize(
    ("status", "candidate", "stop"),
    [
        pytest.param(VehicleStatus.STOPPED, None, None, id="stopped-without-a-stop"),
        pytest.param(VehicleStatus.MOVING, None, _stop(), id="moving-with-an-open-stop"),
        pytest.param(VehicleStatus.OFFLINE, _candidate(), _stop(), id="candidate-and-stop"),
        pytest.param(VehicleStatus.STOPPED, None, _stop(600), id="stop-after-the-last-point"),
        pytest.param(VehicleStatus.MOVING, _candidate(600), None, id="candidate-after-last-point"),
    ],
)
def test_an_inconsistent_stored_aggregate_is_not_restored(
    status: VehicleStatus, candidate: StopCandidate | None, stop: OpenStop | None
) -> None:
    with pytest.raises(InconsistentTracking):
        _restore(_observation(status), candidate, stop)


def test_the_state_of_an_aggregate_cannot_be_assigned_from_outside() -> None:
    tracking = new_tracking()

    with pytest.raises(AttributeError):
        tracking.status = VehicleStatus.STOPPED  # type: ignore[misc]
    with pytest.raises(AttributeError):
        tracking.open_stop = None  # type: ignore[misc]


# --- the configuration windows must be coherent -------------------------------------------------


def test_the_offline_window_must_be_longer_than_the_live_window() -> None:
    with pytest.raises(InvalidValue):
        TrackingConfig(StopDetectionRules(), timedelta(minutes=5), timedelta(minutes=5))


def test_the_live_threshold_must_be_positive() -> None:
    with pytest.raises(InvalidValue):
        TrackingConfig(StopDetectionRules(), timedelta(0), timedelta(minutes=5))
