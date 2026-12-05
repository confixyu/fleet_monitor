"""ProcessTelemetryBatch persists a batch and reports inserted and duplicate counts."""

import uuid
from datetime import timedelta

import pytest

from fleet.processor.application.summaries import EventCounts
from fleet.processor.domain.errors import StoreUnavailable
from fleet.processor.domain.events import AlertRaised, VehicleStateChanged
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import (
    DeviceId,
    EventTime,
    GeoPoint,
    ReceivedTime,
    VehicleId,
    VehicleStatus,
)
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import InMemoryTrackingStore, InMemoryZoneLocator, build_process_batch
from tests.support.tracking import CRITICAL, T0, make_point, new_tracking, stopped_critical_points

pytestmark = pytest.mark.unit


def _point(vehicle: int = 1, seconds: int = 0) -> TelemetryPoint:
    return TelemetryPoint(
        event_id=uuid.uuid4(),
        vehicle_id=VehicleId(uuid.UUID(int=vehicle)),
        device_id=DeviceId(uuid.UUID(int=1000 + vehicle)),
        recorded_at=EventTime(T0 + timedelta(seconds=seconds)),
        received_at=ReceivedTime(T0 + timedelta(seconds=seconds + 2)),
        position=GeoPoint(4.65, -74.08),
    )


async def test_new_points_are_inserted() -> None:
    history = InMemoryTelemetryHistory()

    summary = await build_process_batch(history).execute([_point(seconds=0), _point(seconds=5)])

    assert (summary.inserted, summary.duplicates) == (2, 0)
    assert len(history.rows) == 2


async def test_a_duplicate_does_not_duplicate() -> None:
    history = InMemoryTelemetryHistory()
    use_case = build_process_batch(history)
    await use_case.execute([_point(seconds=0)])

    summary = await use_case.execute([_point(seconds=0), _point(seconds=5)])

    assert (summary.inserted, summary.duplicates) == (1, 1)
    assert len(history.rows) == 2


async def test_the_same_instant_of_two_vehicles_is_not_a_duplicate() -> None:
    history = InMemoryTelemetryHistory()

    summary = await build_process_batch(history).execute([_point(1), _point(2)])

    assert (summary.inserted, summary.duplicates) == (2, 0)


async def test_an_empty_batch_touches_nothing() -> None:
    history = InMemoryTelemetryHistory()

    summary = await build_process_batch(history).execute([])

    assert (summary.inserted, summary.duplicates) == (0, 0)
    assert history.calls == 0


async def test_a_database_failure_propagates() -> None:
    history = InMemoryTelemetryHistory(failures=1)

    with pytest.raises(StoreUnavailable):
        await build_process_batch(history).execute([_point()])


# --- vehicle tracking orchestration --------------------------------------------------------


def _store(count: int = 2) -> InMemoryTrackingStore:
    return InMemoryTrackingStore(
        {new_tracking(n).vehicle_id: new_tracking(n).plate for n in range(1, count + 1)}
    )


async def test_points_are_applied_per_vehicle_in_event_order() -> None:
    store = _store()
    use_case = build_process_batch(InMemoryTelemetryHistory(), store)
    batch = [make_point(60, vehicle=1), make_point(0, vehicle=2), make_point(0, vehicle=1)]

    await use_case.execute(batch)

    first = store.committed[new_tracking(1).vehicle_id]
    assert first.last_seen_at == EventTime(T0 + timedelta(seconds=60))
    assert store.committed[new_tracking(2).vehicle_id].status is VehicleStatus.MOVING


async def test_state_changes_go_to_the_outbox_in_the_same_commit() -> None:
    store = _store()

    summary = await build_process_batch(InMemoryTelemetryHistory(), store).execute(
        [make_point(0, vehicle=1), make_point(10, vehicle=1)]
    )

    assert [type(e) for e in store.outbox] == [VehicleStateChanged, VehicleStateChanged]
    assert summary.events == 2


async def test_a_late_point_produces_no_events() -> None:
    store = _store()
    use_case = build_process_batch(InMemoryTelemetryHistory(), store)
    await use_case.execute([make_point(60)])
    published = list(store.outbox)

    summary = await use_case.execute([make_point(0)])

    assert store.outbox == published
    assert summary.events == 0


async def test_reprocessing_a_batch_leaves_the_same_state_and_event_ids() -> None:
    batch = stopped_critical_points()
    clean = _store()
    await build_process_batch(InMemoryTelemetryHistory(), clean).execute(batch)

    crashing = _store()
    crashing.fail_commits(1)
    use_case = build_process_batch(InMemoryTelemetryHistory(), crashing)
    with pytest.raises(RuntimeError):
        await use_case.execute(batch)
    assert crashing.outbox == []  # nothing from the failed transaction survives
    await use_case.execute(batch)  # the consumer retries the same batch
    await use_case.execute(batch)  # and even a redelivery after the commit changes nothing

    assert crashing.committed == clean.committed
    assert [e.event_id for e in crashing.outbox if isinstance(e, VehicleStateChanged)] == [
        e.event_id for e in clean.outbox if isinstance(e, VehicleStateChanged)
    ]
    assert len(crashing.outbox) == len(clean.outbox)


async def test_the_zone_of_the_batch_reaches_the_aggregate_and_the_alert() -> None:
    store = _store()
    zones = InMemoryZoneLocator(lambda _position: [CRITICAL])

    await build_process_batch(InMemoryTelemetryHistory(), store, zones).execute(
        stopped_critical_points()
    )

    alerts = [e for e in store.outbox if isinstance(e, AlertRaised)]
    assert len(alerts) == 1
    assert alerts[0].zone == CRITICAL
    assert zones.calls == 1  # one lookup per batch


async def test_history_is_saved_even_when_the_state_transaction_fails() -> None:
    history = InMemoryTelemetryHistory()
    store = _store()
    store.fail_commits(1)

    with pytest.raises(RuntimeError):
        await build_process_batch(history, store).execute([make_point(0)])

    assert len(history.rows) == 1
    assert store.committed == {}


async def test_an_empty_batch_does_not_open_a_transaction() -> None:
    store = _store()

    await build_process_batch(InMemoryTelemetryHistory(), store).execute([])

    assert store.transactions == 0


async def test_the_summary_counts_what_the_batch_did() -> None:
    store = _store()
    zones = InMemoryZoneLocator(lambda _position: [CRITICAL])
    batch = stopped_critical_points()

    summary = await build_process_batch(InMemoryTelemetryHistory(), store, zones).execute(batch)

    assert (summary.applied, summary.late) == (len(batch), 0)
    assert summary.counts.state_updates == len(batch)
    assert summary.counts.state_changes == 2  # unknown -> moving, then moving -> stopped
    assert (summary.counts.stops_opened, summary.counts.stops_closed) == (1, 0)
    assert summary.counts.alerts == 1


async def test_a_redelivered_batch_counts_every_point_as_late() -> None:
    store = _store()
    use_case = build_process_batch(InMemoryTelemetryHistory(), store)
    batch = [make_point(0), make_point(10), make_point(20)]
    await use_case.execute(batch)

    summary = await use_case.execute(batch)

    assert (summary.applied, summary.late) == (0, 3)
    assert summary.counts == EventCounts()


async def test_points_of_vehicles_outside_the_fleet_are_neither_applied_nor_late() -> None:
    summary = await build_process_batch(InMemoryTelemetryHistory(), _store(1)).execute(
        [make_point(0, vehicle=7)]
    )

    assert (summary.inserted, summary.applied, summary.late) == (1, 0, 0)


async def test_leaving_a_stop_is_counted_as_a_closed_stop() -> None:
    store = _store()
    use_case = build_process_batch(
        InMemoryTelemetryHistory(), store, InMemoryZoneLocator(lambda _position: [CRITICAL])
    )
    await use_case.execute([make_point(30 * n, speed=1.0) for n in range(4)])

    summary = await use_case.execute([make_point(200, speed=40.0)])

    assert (summary.counts.stops_closed, summary.counts.state_changes) == (1, 1)


async def test_a_batch_in_reverse_order_still_opens_the_stop_and_loses_no_point() -> None:
    """Points of a vehicle are applied by `recorded_at`, whatever order Kafka delivers them."""
    store = _store()
    use_case = build_process_batch(InMemoryTelemetryHistory(), store)
    scrambled = [make_point(seconds, speed=1.0) for seconds in (90, 60, 30, 0)]

    summary = await use_case.execute(scrambled)

    assert summary.late == 0
    assert summary.counts.stops_opened == 1
    assert store.committed[new_tracking().vehicle_id].status is VehicleStatus.STOPPED
