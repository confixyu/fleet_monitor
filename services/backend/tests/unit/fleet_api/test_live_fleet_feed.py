"""`LiveFleetFeed` with a fake clock and no I/O (RF-21, RF-22, RNF-02)."""

import ast
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest

from fleet.fleet_api.application import live_fleet_feed
from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed
from fleet.fleet_api.domain.values import VehicleView
from tests.fakes.clock import T0, FixedClock
from tests.fakes.fleet_api import alert_view, vehicle_view

pytestmark = pytest.mark.unit

WINDOW_S = 1.0
VEHICLES = 100
CHANGES = 500
STEP_S = 0.001


def _feed(clock: FixedClock, remembered_ids: int = 1000, max_alerts: int = 50) -> LiveFleetFeed:
    return LiveFleetFeed(clock, WINDOW_S, remembered_ids, max_alerts)


def _change(number: int, round_: int, seen_after_s: float = 0.0) -> VehicleView:
    """The state of vehicle `number` written by change `round_` (kept in `speed_kmh`)."""
    view = vehicle_view(number, seen_at=T0 + timedelta(seconds=seen_after_s))
    return replace(view, speed_kmh=float(round_))


def _event_id(index: int) -> uuid.UUID:
    return uuid.UUID(int=1_000_000 + index)


def test_500_changes_of_100_vehicles_in_one_second_make_one_batch_of_100_latest_states() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    for index in range(CHANGES):
        feed.vehicle_changed(_event_id(index), _change(index % VEHICLES + 1, index, index * STEP_S))
        clock.advance(STEP_S)

    assert subscription.poll().vehicles == []  # the window has not closed yet
    clock.advance(WINDOW_S)
    batch = subscription.poll()

    assert len(batch.vehicles) == VEHICLES
    assert {v.vehicle_id.int: v.speed_kmh for v in batch.vehicles} == {
        number: float(CHANGES - VEHICLES + number - 1) for number in range(1, VEHICLES + 1)
    }
    clock.advance(WINDOW_S)
    assert subscription.poll().vehicles == []  # one batch, not several


def test_a_batch_is_sent_at_most_once_per_window_for_each_connection() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    feed.vehicle_changed(_event_id(1), _change(1, 1))
    clock.advance(WINDOW_S)
    assert len(subscription.poll().vehicles) == 1
    feed.vehicle_changed(_event_id(2), _change(2, 2))
    clock.advance(WINDOW_S / 2)

    assert subscription.poll().vehicles == []
    clock.advance(WINDOW_S / 2)
    assert [v.vehicle_id.int for v in subscription.poll().vehicles] == [2]


def test_every_connection_gets_its_own_batch() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    first, second = feed.subscribe(), feed.subscribe()

    feed.vehicle_changed(_event_id(1), _change(1, 1))
    clock.advance(WINDOW_S)

    assert len(first.poll().vehicles) == 1
    assert len(second.poll().vehicles) == 1


def test_a_change_with_the_same_event_id_is_applied_once() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    assert feed.vehicle_changed(_event_id(1), _change(1, 1)) is True
    subscription.poll()
    clock.advance(WINDOW_S)
    subscription.poll()
    # The broker delivers it again after the first batch left, with an old state in its place.
    assert feed.vehicle_changed(_event_id(1), _change(1, 1)) is False
    clock.advance(WINDOW_S)

    assert subscription.poll().vehicles == []


def test_an_older_state_never_replaces_a_newer_one_of_the_same_vehicle() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    feed.vehicle_changed(_event_id(1), _change(1, round_=2, seen_after_s=10))
    feed.vehicle_changed(_event_id(2), _change(1, round_=1, seen_after_s=5))
    clock.advance(WINDOW_S)

    assert [v.speed_kmh for v in subscription.poll().vehicles] == [2.0]


def test_alerts_leave_at_once_without_waiting_for_the_window() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    assert feed.alert_raised(alert_view(1).id, alert_view(1)) is True

    batch = subscription.poll()
    assert [a.id for a in batch.alerts] == [alert_view(1).id]
    assert subscription.poll().alerts == []


def test_an_alert_with_the_same_id_is_delivered_once() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    assert feed.alert_raised(alert_view(1).id, alert_view(1)) is True
    assert feed.alert_raised(alert_view(1).id, alert_view(1)) is False

    assert len(subscription.poll().alerts) == 1


def test_a_slow_connection_keeps_the_latest_state_of_each_vehicle() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    for round_ in range(1, 11):  # ten seconds without anyone reading
        feed.vehicle_changed(_event_id(round_), _change(1, round_, seen_after_s=round_))
        clock.advance(WINDOW_S)

    vehicles = subscription.poll().vehicles
    assert [(v.vehicle_id.int, v.speed_kmh) for v in vehicles] == [(1, 10.0)]


def test_a_slow_connection_keeps_the_newest_alerts_when_its_queue_is_full() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock, max_alerts=3)
    subscription = feed.subscribe()

    for number in range(1, 6):
        feed.alert_raised(alert_view(number).id, alert_view(number))

    assert [a.plate for a in subscription.poll().alerts] == ["ABC003", "ABC004", "ABC005"]


def test_remembered_ids_are_bounded_and_the_oldest_is_forgotten_first() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock, remembered_ids=2)

    assert feed.vehicle_changed(_event_id(1), _change(1, 1)) is True
    assert feed.vehicle_changed(_event_id(2), _change(1, 2)) is True
    assert feed.vehicle_changed(_event_id(3), _change(1, 3)) is True  # pushes id 1 out

    assert feed.vehicle_changed(_event_id(2), _change(1, 2)) is False
    assert feed.vehicle_changed(_event_id(1), _change(1, 1)) is True


def test_vehicle_and_alert_ids_do_not_collide() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    same_id = uuid.UUID(int=77)

    assert feed.vehicle_changed(same_id, _change(1, 1)) is True
    assert feed.alert_raised(same_id, alert_view(1)) is True


def test_an_unsubscribed_connection_receives_nothing_more() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    feed.unsubscribe(subscription)
    feed.vehicle_changed(_event_id(1), _change(1, 1))
    feed.alert_raised(alert_view(1).id, alert_view(1))
    clock.advance(WINDOW_S)

    batch = subscription.poll()
    assert batch.vehicles == []
    assert batch.alerts == []


def test_time_to_next_batch_tells_how_long_to_wait() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    subscription = feed.subscribe()

    assert subscription.seconds_until_due() is None  # nothing pending: wait for a wake-up
    feed.vehicle_changed(_event_id(1), _change(1, 1))
    clock.advance(0.25)

    assert subscription.seconds_until_due() == pytest.approx(0.75)
    clock.advance(WINDOW_S)
    assert subscription.seconds_until_due() == 0.0


def test_a_subscription_tells_its_listener_whenever_something_is_queued() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    wakeups: list[str] = []
    feed.subscribe(lambda: wakeups.append("ready"))

    feed.vehicle_changed(_event_id(1), _change(1, 1))
    feed.alert_raised(alert_view(1).id, alert_view(1))

    assert wakeups == ["ready", "ready"]


def test_a_stale_state_does_not_wake_the_listener() -> None:
    clock = FixedClock(T0)
    feed = _feed(clock)
    wakeups: list[str] = []
    feed.subscribe(lambda: wakeups.append("ready"))

    feed.vehicle_changed(_event_id(1), _change(1, 2, seen_after_s=10))
    feed.vehicle_changed(_event_id(2), _change(1, 1, seen_after_s=5))  # stale: nothing queued

    assert wakeups == ["ready"]


def test_the_application_layer_of_the_feed_does_not_depend_on_asyncio() -> None:
    source = ast.parse(open(live_fleet_feed.__file__).read())  # noqa: SIM115, PTH123
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(source)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(source)
        if isinstance(node, ast.ImportFrom)
    }

    assert "asyncio" not in imported
