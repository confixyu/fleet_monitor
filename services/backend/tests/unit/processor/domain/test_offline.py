"""`VehicleTracking.sweep` marks offline by reception time, not by the device clock."""

from datetime import timedelta

import pytest

from fleet.processor.domain.events import DomainEvent, VehicleStateChanged
from fleet.processor.domain.values import ReceivedTime, VehicleStatus
from tests.support.tracking import CONFIG, CRITICAL, POLICIES, T0, make_point, new_tracking

pytestmark = pytest.mark.unit


def _received(seconds: float) -> ReceivedTime:
    return ReceivedTime(T0 + timedelta(seconds=seconds))


def test_a_vehicle_silent_for_more_than_five_minutes_goes_offline() -> None:
    tracking = new_tracking()
    tracking.apply(make_point(0, delay_s=0), [CRITICAL], CONFIG, POLICIES)

    [event] = tracking.sweep(_received(6 * 60), CONFIG, POLICIES)

    assert isinstance(event, VehicleStateChanged)
    assert (event.status, event.previous_status) == (VehicleStatus.OFFLINE, VehicleStatus.MOVING)
    assert event.zone == CRITICAL
    assert tracking.status is VehicleStatus.OFFLINE


def test_exactly_five_minutes_is_not_yet_offline() -> None:
    tracking = new_tracking()
    tracking.apply(make_point(0, delay_s=0), [], CONFIG, POLICIES)

    assert tracking.sweep(_received(5 * 60), CONFIG, POLICIES) == []
    assert tracking.status is VehicleStatus.MOVING


def test_an_offline_vehicle_is_not_marked_twice() -> None:
    tracking = new_tracking()
    tracking.apply(make_point(0, delay_s=0), [], CONFIG, POLICIES)
    tracking.sweep(_received(6 * 60), CONFIG, POLICIES)

    assert tracking.sweep(_received(12 * 60), CONFIG, POLICIES) == []


def test_a_vehicle_never_seen_is_not_marked_offline() -> None:
    assert new_tracking().sweep(_received(3600), CONFIG, POLICIES) == []


def test_a_phone_clock_ten_minutes_behind_does_not_go_offline() -> None:
    tracking = new_tracking()
    # event time is 10 minutes behind the server; the reception time is what counts
    point = make_point(0, delay_s=600)
    tracking.apply(point, [], CONFIG, POLICIES)
    now = ReceivedTime(point.received_at.value + timedelta(seconds=30))

    assert tracking.sweep(now, CONFIG, POLICIES) == []
    assert tracking.status is VehicleStatus.MOVING


def test_a_new_point_brings_an_offline_vehicle_back() -> None:
    tracking = new_tracking()
    tracking.apply(make_point(0, delay_s=0), [], CONFIG, POLICIES)
    tracking.sweep(_received(6 * 60), CONFIG, POLICIES)

    [event] = tracking.apply(make_point(7 * 60), [], CONFIG, POLICIES).events

    assert isinstance(event, VehicleStateChanged)
    assert (event.previous_status, event.status) == (VehicleStatus.OFFLINE, VehicleStatus.MOVING)


def test_the_offline_event_differs_from_the_previous_event_of_the_vehicle() -> None:
    tracking = new_tracking()
    [moving] = tracking.apply(make_point(0, delay_s=0), [], CONFIG, POLICIES).events
    [offline] = tracking.sweep(_received(6 * 60), CONFIG, POLICIES)

    assert isinstance(moving, VehicleStateChanged)
    assert isinstance(offline, VehicleStateChanged)
    assert moving.event_id != offline.event_id


def test_offline_events_are_reproducible() -> None:
    def run() -> list[DomainEvent]:
        tracking = new_tracking()
        tracking.apply(make_point(0, delay_s=0), [], CONFIG, POLICIES)
        return tracking.sweep(_received(400), CONFIG, POLICIES)

    assert run() == run()
