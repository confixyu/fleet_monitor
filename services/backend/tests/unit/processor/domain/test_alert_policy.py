"""Alert policies through `apply` and `sweep`: I3 (one alert per type) and I4 (live only)."""

from collections.abc import Sequence
from datetime import timedelta

import pytest

from fleet.processor.domain.alert_policy import AlertPolicy, ProlongedStopInCriticalZone
from fleet.processor.domain.events import AlertRaised, DomainEvent
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import (
    AlertId,
    AlertSeverity,
    AlertType,
    EventTime,
    ReceivedTime,
    VehicleStatus,
    ZoneRef,
)
from tests.support.tracking import (
    CONFIG,
    CRITICAL,
    DEPOT,
    POLICIES,
    POLICY,
    T0,
    make_point,
    new_tracking,
)

pytestmark = pytest.mark.unit

STOP_MINUTES = (0, 0.5, 1, 1.5)  # a stop confirmed after 90 s, starting at T0


def _apply(tracking: VehicleTracking, point: TelemetryPoint, zone: ZoneRef) -> list[DomainEvent]:
    return tracking.apply(point, [zone], CONFIG, POLICIES).events


def _stopped_in(zone: ZoneRef, *, delay_s: float = 2.0) -> VehicleTracking:
    tracking = new_tracking()
    for minutes in STOP_MINUTES:
        _apply(tracking, make_point(minutes * 60, speed=1.0, delay_s=delay_s), zone)
    assert tracking.open_stop is not None
    return tracking


def _alerts(events: list[DomainEvent]) -> list[AlertRaised]:
    return [e for e in events if isinstance(e, AlertRaised)]


def _live(
    tracking: VehicleTracking,
    minutes: float,
    policies: Sequence[AlertPolicy] = POLICIES,
    zone: ZoneRef = CRITICAL,
    speed: float = 1.0,
) -> list[DomainEvent]:
    """A live point `minutes` after T0: the alert policies are asked at its event time (I6)."""
    return tracking.apply(make_point(minutes * 60, speed=speed), [zone], CONFIG, policies).events


def test_evaluating_the_alerts_is_not_part_of_the_public_interface() -> None:
    """Callers can only reach the alert rules through `apply` and `sweep`."""
    assert not hasattr(VehicleTracking, "evaluate_alerts")


def test_the_alert_fires_at_the_exact_minute() -> None:
    tracking = _stopped_in(CRITICAL)

    assert _alerts(_live(tracking, 19.99)) == []
    [alert] = _alerts(_live(tracking, 20))

    assert alert.alert_type is AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE
    assert alert.zone == CRITICAL
    assert alert.stop_started_at == EventTime(T0)
    assert alert.triggered_at == EventTime(T0 + timedelta(minutes=20))


def test_a_live_point_after_21_minutes_raises_the_alert() -> None:
    tracking = _stopped_in(CRITICAL)

    events = _apply(tracking, make_point(21 * 60, speed=1.0), CRITICAL)

    assert len(_alerts(events)) == 1


def test_only_one_alert_per_stop_however_often_it_is_evaluated() -> None:
    tracking = _stopped_in(CRITICAL)
    raised = _alerts(_live(tracking, 21))

    for minutes in (22, 23, 30):
        raised += _alerts(_live(tracking, minutes))
        raised += _alerts(tracking.sweep(_received(minutes + 0.5), CONFIG, POLICIES))

    assert len(raised) == 1


def test_a_deferred_point_never_raises_an_alert() -> None:
    tracking = _stopped_in(CRITICAL)

    events = _apply(tracking, make_point(25 * 60, speed=1.0, delay_s=600), CRITICAL)

    assert _alerts(events) == []
    assert tracking.open_stop is not None
    assert tracking.open_stop.raised == frozenset()


def test_a_late_point_never_raises_an_alert() -> None:
    tracking = _stopped_in(CRITICAL)
    _apply(tracking, make_point(10 * 60, speed=1.0), CRITICAL)

    assert _apply(tracking, make_point(5 * 60, speed=1.0), CRITICAL) == []


def test_a_stop_in_a_depot_never_raises_an_alert() -> None:
    tracking = _stopped_in(DEPOT)

    assert _alerts(_live(tracking, 30, zone=DEPOT)) == []


def test_a_moving_vehicle_never_raises_an_alert() -> None:
    tracking = new_tracking()
    _live(tracking, 0, speed=40)

    assert _alerts(_live(tracking, 30, speed=40)) == []


def test_the_alert_identifier_is_deterministic() -> None:
    [first] = _alerts(_live(_stopped_in(CRITICAL), 21))
    [second] = _alerts(_live(_stopped_in(CRITICAL), 21))

    assert first.alert_id == second.alert_id
    assert first.alert_id == AlertId.derive(first.stop_id, first.alert_type)


def test_the_policy_threshold_comes_from_its_configuration() -> None:
    tracking = _stopped_in(CRITICAL)
    short = ProlongedStopInCriticalZone(alert_after=timedelta(minutes=2))

    assert len(_alerts(_live(tracking, 2, [short]))) == 1


def test_the_event_carries_what_the_policy_decided() -> None:
    tracking = _stopped_in(CRITICAL)
    warning = ProlongedStopInCriticalZone(
        alert_after=timedelta(minutes=2), severity=AlertSeverity.WARNING
    )

    [alert] = _alerts(_live(tracking, 2, [warning]))

    assert alert.severity is AlertSeverity.WARNING


def test_the_severity_of_a_sweep_alert_is_the_one_the_policy_decided() -> None:
    tracking = _stopped_in(CRITICAL)
    _live(tracking, 18)
    warning = ProlongedStopInCriticalZone(
        alert_after=timedelta(minutes=20), severity=AlertSeverity.WARNING
    )

    [alert] = _alerts(tracking.sweep(_received(20.5), CONFIG, [warning]))

    assert alert.severity is AlertSeverity.WARNING


def test_the_aggregate_records_each_raised_type_on_the_stop() -> None:
    tracking = _stopped_in(CRITICAL)

    _live(tracking, 21)

    assert tracking.open_stop is not None
    assert tracking.open_stop.raised == frozenset({POLICY.alert_type})


def test_two_policies_of_the_same_type_alert_once() -> None:
    tracking = _stopped_in(CRITICAL)
    early = ProlongedStopInCriticalZone(alert_after=timedelta(minutes=1))

    events = _live(tracking, 21, [early, POLICY])

    assert len(_alerts(events)) == 1


def test_a_vehicle_without_an_open_stop_is_not_even_asked() -> None:
    class Spy:
        alert_type = POLICY.alert_type
        asked = 0

        def evaluate(self, tracking: VehicleTracking, now: EventTime) -> AlertRaised | None:
            self.asked += 1
            return None

    spy = Spy()
    tracking = new_tracking()
    _live(tracking, 0, speed=40)

    _live(tracking, 30, [spy], speed=40)
    tracking.sweep(_received(30.5), CONFIG, [spy])

    assert spy.asked == 0


# --- the sweep (RF-10): alerts only for stops described by live data (I4) -----------------------


def _received(minutes: float) -> ReceivedTime:
    return ReceivedTime(T0 + timedelta(minutes=minutes))


def test_the_sweep_alerts_a_stop_whose_last_point_was_live() -> None:
    tracking = _stopped_in(CRITICAL)
    _apply(tracking, make_point(18 * 60, speed=1.0), CRITICAL)  # last reception: minute 18

    events = tracking.sweep(_received(20.5), CONFIG, POLICIES)

    [alert] = _alerts(events)
    assert alert.triggered_at == EventTime(T0 + timedelta(minutes=20.5))


def test_the_sweep_does_not_alert_for_a_stop_known_only_from_deferred_data() -> None:
    tracking = new_tracking()
    for minutes in (0, 0.5, 1, 1.5, 21):  # all received an hour late
        _apply(tracking, make_point(minutes * 60, speed=1.0, delay_s=3600), CRITICAL)
    assert tracking.open_stop is not None
    received = tracking.last_received_at
    assert received is not None

    events = tracking.sweep(ReceivedTime(received.value + timedelta(seconds=30)), CONFIG, POLICIES)

    assert events == []
    assert tracking.open_stop.raised == frozenset()


def test_a_live_point_after_deferred_ones_lets_the_sweep_alert_again() -> None:
    tracking = new_tracking()
    for minutes in (0, 0.5, 1, 1.5):  # the stop was uploaded three minutes late
        _apply(tracking, make_point(minutes * 60, speed=1.0, delay_s=180), CRITICAL)
    _apply(tracking, make_point(16 * 60, speed=1.0), CRITICAL)  # live; the stop is 16 min old

    events = tracking.sweep(_received(20.5), CONFIG, POLICIES)

    assert len(_alerts(events)) == 1


def test_a_silent_vehicle_goes_offline_and_does_not_alert() -> None:
    tracking = _stopped_in(CRITICAL)
    _apply(tracking, make_point(18 * 60, speed=1.0), CRITICAL)

    events = tracking.sweep(_received(30), CONFIG, POLICIES)

    assert _alerts(events) == []
    assert tracking.status is VehicleStatus.OFFLINE
