"""SweepVehicleStates: offline by reception time and alerts for vehicles that stopped sending."""

from datetime import timedelta

import pytest

from fleet.processor.domain.events import AlertRaised, VehicleStateChanged
from fleet.processor.domain.values import VehicleStatus
from tests.fakes.clock import FixedClock
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import (
    InMemoryTrackingStore,
    InMemoryZoneLocator,
    build_process_batch,
    build_sweep,
)
from tests.support.tracking import CRITICAL, T0, make_point, new_tracking

pytestmark = pytest.mark.unit


def _store() -> InMemoryTrackingStore:
    tracking = new_tracking()
    return InMemoryTrackingStore({tracking.vehicle_id: tracking.plate})


async def _feed(store: InMemoryTrackingStore, *minutes_and_speed: tuple[float, float]) -> None:
    use_case = build_process_batch(
        InMemoryTelemetryHistory(), store, InMemoryZoneLocator(lambda _p: [CRITICAL])
    )
    await use_case.execute(
        [make_point(minutes * 60, speed=speed) for minutes, speed in minutes_and_speed]
    )
    store.outbox.clear()


async def test_a_vehicle_with_no_reception_for_six_minutes_goes_offline() -> None:
    store = _store()
    await _feed(store, (0, 30))
    sweep = build_sweep(store, FixedClock(T0 + timedelta(minutes=6, seconds=2)))

    summary = await sweep.execute()

    [event] = store.outbox
    assert isinstance(event, VehicleStateChanged)
    assert event.status is VehicleStatus.OFFLINE
    assert store.committed[new_tracking().vehicle_id].status is VehicleStatus.OFFLINE
    assert summary.events == 1


async def test_a_vehicle_received_four_minutes_ago_stays_as_it_is() -> None:
    store = _store()
    await _feed(store, (0, 30))

    await build_sweep(store, FixedClock(T0 + timedelta(minutes=4))).execute()

    assert store.outbox == []


async def test_a_sweep_does_not_mark_the_same_vehicle_twice() -> None:
    store = _store()
    await _feed(store, (0, 30))
    sweep = build_sweep(store, FixedClock(T0 + timedelta(minutes=6)))
    await sweep.execute()

    await sweep.execute()

    assert len(store.outbox) == 1


async def test_a_vehicle_that_stopped_sending_while_stopped_gets_its_alert() -> None:
    store = _store()
    # slow from minute 0 to 18, then the phone goes quiet; the last reception is minute 18
    await _feed(store, *((minute / 2, 1.0) for minute in range(0, 37)))
    clock = FixedClock(T0 + timedelta(minutes=20, seconds=30))

    summary = await build_sweep(store, clock).execute()

    [alert] = [e for e in store.outbox if isinstance(e, AlertRaised)]
    assert alert.zone == CRITICAL
    assert summary.events == 1


async def test_the_sweep_alerts_only_once() -> None:
    store = _store()
    await _feed(store, *((minute / 2, 1.0) for minute in range(0, 37)))
    sweep = build_sweep(store, FixedClock(T0 + timedelta(minutes=20, seconds=30)))
    await sweep.execute()

    await sweep.execute()

    assert len([e for e in store.outbox if isinstance(e, AlertRaised)]) == 1


async def test_a_stopped_vehicle_silent_for_long_goes_offline_without_an_alert() -> None:
    store = _store()
    await _feed(store, *((minute / 2, 1.0) for minute in range(0, 37)))
    # last reception at minute 18; at minute 30 it has been silent for 12 minutes
    await build_sweep(store, FixedClock(T0 + timedelta(minutes=30))).execute()

    kinds = [type(e) for e in store.outbox]
    assert kinds == [VehicleStateChanged]


async def test_a_failed_commit_keeps_the_vehicle_for_the_next_sweep() -> None:
    store = _store()
    await _feed(store, (0, 30))
    store.fail_commits(1)
    sweep = build_sweep(store, FixedClock(T0 + timedelta(minutes=6)))
    with pytest.raises(RuntimeError):
        await sweep.execute()

    await sweep.execute()

    assert len(store.outbox) == 1


async def test_the_summary_counts_the_vehicle_that_went_offline() -> None:
    store = _store()
    await _feed(store, (0, 30))

    summary = await build_sweep(store, FixedClock(T0 + timedelta(minutes=6))).execute()

    assert (summary.candidates, summary.events) == (1, 1)
    assert summary.counts.state_changes == 1
    assert summary.counts.alerts == 0


async def test_the_summary_counts_the_alert() -> None:
    store = _store()
    await _feed(store, *((minute / 2, 1.0) for minute in range(0, 37)))

    summary = await build_sweep(store, FixedClock(T0 + timedelta(minutes=20, seconds=30))).execute()

    assert summary.counts.alerts == 1


async def test_a_deferred_sync_of_a_past_stop_in_a_critical_zone_raises_no_alert() -> None:
    """I4: data synced late describes the past, so the sweeper must not alert for it either."""
    store = _store()
    use_case = build_process_batch(
        InMemoryTelemetryHistory(), store, InMemoryZoneLocator(lambda _p: [CRITICAL])
    )
    # a 21-minute stop that happened an hour ago, uploaded now: every point is deferred
    await use_case.execute([make_point(30 * n, speed=1.0, delay_s=3600) for n in range(43)])
    store.outbox.clear()
    last_reception = T0 + timedelta(minutes=21, seconds=3600)
    # The precondition that makes the test mean something: there is a stop, old enough to alert
    # if the sweep forgot I4. Without it the assertions below would hold for any sweep.
    open_stop = store.committed[new_tracking().vehicle_id].open_stop
    assert open_stop is not None
    assert open_stop.raised == frozenset()

    summary = await build_sweep(store, FixedClock(last_reception + timedelta(seconds=30))).execute()

    assert [e for e in store.outbox if isinstance(e, AlertRaised)] == []
    assert summary.counts.alerts == 0
