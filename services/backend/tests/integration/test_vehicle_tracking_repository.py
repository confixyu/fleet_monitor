"""The Postgres unit of work and tracking repository against a real database (role processor_rw)."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import timedelta

import asyncpg
import psycopg
import pytest

from fleet.processor.domain.errors import (
    INVALID_STORED_STATE,
    STATE_NOT_WRITTEN,
    StoreConflict,
    StoreRejected,
    StoreUnavailable,
)
from fleet.processor.domain.events import DomainEvent, VehicleStateChanged
from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import (
    AlertType,
    ReceivedTime,
    VehicleStatus,
    ZoneId,
    ZoneRef,
    ZoneType,
)
from fleet.processor.infrastructure import postgres_vehicle_tracking_repository as repository
from fleet.processor.infrastructure.postgres_unit_of_work import PostgresUnitOfWork
from fleet.processor.infrastructure.tracking_event_mappers import TrackingEventMapper
from tests.integration.conftest import TestDatabase
from tests.integration.tracking_tools import (
    QUERY_TIMEOUT_S,
    apply_points,
    insert_zone,
    processor_pool,
    rows,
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
    stopped_critical_points,
    vehicle_id,
)

pytestmark = pytest.mark.integration

MAPPER = TrackingEventMapper("vehicle.state-changed.v1", "alerts.v1")
BLOCK_PROBE_S = 0.3  # how long a waiting transaction is observed to stay blocked
STOP_MINUTES = 21.0


@pytest.fixture
async def pool(database: TestDatabase) -> AsyncIterator[asyncpg.Pool]:
    async with processor_pool(database) as connection_pool:
        insert_zone(database, CRITICAL, (HERE.lat, HERE.lon))
        insert_zone(database, DEPOT, (HERE.lat + 1.0, HERE.lon))
        yield connection_pool


def _uow(pool: asyncpg.Pool) -> PostgresUnitOfWork:
    return PostgresUnitOfWork(pool, QUERY_TIMEOUT_S, MAPPER)


async def _save(
    pool: asyncpg.Pool, tracking: VehicleTracking, events: Sequence[DomainEvent]
) -> None:
    uow = _uow(pool)
    async with uow:
        await uow.trackings.save_many([tracking], events)
        await uow.outbox.add_many(events)
        await uow.commit()


async def _load(pool: asyncpg.Pool, number: int = 1) -> VehicleTracking:
    uow = _uow(pool)
    async with uow:
        loaded = await uow.trackings.get_many([vehicle_id(number)])
    return loaded[vehicle_id(number)]


async def test_a_vehicle_without_state_loads_as_an_initial_aggregate_with_its_plate(
    pool: asyncpg.Pool,
) -> None:
    loaded = await _load(pool, 2)

    assert loaded == new_tracking(2)
    assert loaded.plate.value == "ABC002"


async def test_a_vehicle_unknown_to_the_fleet_is_left_out(pool: asyncpg.Pool) -> None:
    uow = _uow(pool)
    async with uow:
        loaded = await uow.trackings.get_many([vehicle_id(1), vehicle_id(99)])

    assert set(loaded) == {vehicle_id(1)}


async def test_a_moving_vehicle_with_a_stop_candidate_survives_a_round_trip(
    pool: asyncpg.Pool,
) -> None:
    tracking = new_tracking()
    events = apply_points(tracking, [make_point(0, speed=30.0), make_point(30, speed=1.0)])
    assert tracking.candidate is not None

    await _save(pool, tracking, events)

    assert await _load(pool) == tracking


async def test_an_open_stop_survives_a_round_trip_and_is_one_row(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    events = apply_points(tracking, stopped_critical_points(STOP_MINUTES - 5))
    assert tracking.open_stop is not None

    await _save(pool, tracking, events)

    assert await _load(pool) == tracking
    assert rows(database, "SELECT count(*) FROM fleet.stops WHERE ended_at IS NULL") == [(1,)]
    state = rows(database, "SELECT status, stopped_since FROM fleet.vehicle_state")
    assert state == [("stopped", tracking.open_stop.started_at.value)]


async def test_a_closed_stop_is_kept_with_its_end_and_the_vehicle_moves_on(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    await _save(pool, tracking, apply_points(tracking, stopped_critical_points(STOP_MINUTES - 5)))
    leaving = make_point(30 * 100, speed=40.0, offset_m=500.0)

    events = apply_points(tracking, [leaving], zone=None)
    await _save(pool, tracking, events)

    loaded = await _load(pool)
    assert loaded == tracking
    assert loaded.open_stop is None
    assert loaded.status is VehicleStatus.MOVING
    stops = rows(database, "SELECT ended_at IS NOT NULL FROM fleet.stops")
    assert stops == [(True,)]


async def test_a_stop_that_starts_and_ends_in_one_batch_is_stored_closed(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    slow = stopped_critical_points(STOP_MINUTES - 15)
    leaving = make_point(30 * 100, speed=40.0, offset_m=500.0)
    events = apply_points(tracking, [*slow, leaving])

    await _save(pool, tracking, events)

    assert rows(database, "SELECT count(*), count(ended_at) FROM fleet.stops") == [(1, 1)]
    assert tracking.open_stop is None


async def test_an_alert_is_stored_once_even_when_the_same_events_are_saved_again(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    events = apply_points(tracking, stopped_critical_points(STOP_MINUTES))
    assert tracking.open_stop is not None
    assert tracking.open_stop.raised == {AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE}

    await _save(pool, tracking, events)
    await _save(pool, tracking, events)  # a reprocessed batch yields the same events

    assert rows(database, "SELECT count(*) FROM fleet.alerts") == [(1,)]
    assert rows(database, "SELECT count(*) FROM fleet.stops") == [(1,)]
    published = [event for event in events if MAPPER.to_record(event) is not None]
    assert rows(database, "SELECT count(*) FROM fleet.outbox") == [(len(published),)]
    reloaded = await _load(pool)
    assert reloaded == tracking
    assert reloaded.open_stop is not None
    assert reloaded.open_stop.raised == {AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE}


async def test_state_never_moves_back_and_a_dropped_write_aborts_the_transaction(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    newer = new_tracking()
    await _save(pool, newer, apply_points(newer, [make_point(600)]))
    older = new_tracking()
    stale = apply_points(older, stopped_critical_points(STOP_MINUTES - 15))  # opens a stop

    with pytest.raises(StoreRejected) as raised:  # the guard dropped the state: nothing else counts
        await _save(pool, older, stale)

    assert raised.value.sqlstate == STATE_NOT_WRITTEN

    assert rows(database, "SELECT last_seen_at FROM fleet.vehicle_state") == [
        (T0 + timedelta(seconds=600),)
    ]
    assert rows(database, "SELECT count(*) FROM fleet.stops") == [(0,)]
    published_before = len([e for e in stale if MAPPER.to_record(e) is not None])
    assert published_before > 0
    assert rows(database, "SELECT count(*) FROM fleet.outbox") == [(1,)]  # only the newer one


async def test_going_offline_keeps_the_last_reading_time(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    await _save(pool, tracking, apply_points(tracking, [make_point(0)]))
    silent = tracking.sweep(ReceivedTime(T0 + timedelta(minutes=6)), CONFIG, POLICIES)

    await _save(pool, tracking, silent)

    assert rows(database, "SELECT status, last_seen_at FROM fleet.vehicle_state") == [
        ("offline", T0)
    ]


async def test_nothing_is_visible_until_commit_and_a_failure_rolls_everything_back(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    tracking = new_tracking()
    events = apply_points(tracking, [make_point(0)])
    uow = _uow(pool)

    with pytest.raises(RuntimeError, match="abort"):
        async with uow:
            await uow.trackings.save_many([tracking], events)
            await uow.outbox.add_many(events)
            assert rows(database, "SELECT count(*) FROM fleet.vehicle_state") == [(0,)]
            raise RuntimeError("abort")

    assert rows(database, "SELECT count(*) FROM fleet.vehicle_state") == [(0,)]
    assert rows(database, "SELECT count(*) FROM fleet.outbox") == [(0,)]


async def test_the_consumer_blocks_the_sweeper_and_the_sweep_loses_nothing(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    silent = new_tracking()
    await _save(pool, silent, apply_points(silent, [make_point(0)]))
    now = ReceivedTime(T0 + timedelta(minutes=6))  # the vehicle looks silent to the sweeper
    consumer, sweeper = _uow(pool), _uow(pool)

    async with consumer:
        loaded = (await consumer.trackings.get_many([vehicle_id(1)]))[vehicle_id(1)]
        async with sweeper:  # while the consumer holds the row, the sweeper skips it
            skipped = await sweeper.trackings.find_sweep_candidates(now, CONFIG.offline_after)
        assert skipped == []
        events = apply_points(loaded, [make_point(360)])  # a fresh point arrives
        await consumer.trackings.save_many([loaded], events)
        await consumer.commit()

    async with sweeper:
        candidates = await sweeper.trackings.find_sweep_candidates(now, CONFIG.offline_after)
    assert candidates == []  # the point made it recent: no stale offline update can happen
    assert rows(database, "SELECT status FROM fleet.vehicle_state") == [("moving",)]


async def test_a_consumer_waits_for_the_sweeper_and_then_sees_its_state(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    silent = new_tracking()
    await _save(pool, silent, apply_points(silent, [make_point(0)]))
    now = ReceivedTime(T0 + timedelta(minutes=6))
    sweeper, consumer = _uow(pool), _uow(pool)

    async def consume() -> list[DomainEvent]:
        async with consumer:
            loaded = (await consumer.trackings.get_many([vehicle_id(1)]))[vehicle_id(1)]
            events = apply_points(loaded, [make_point(360)])
            await consumer.trackings.save_many([loaded], events)
            await consumer.commit()
        return events

    async with sweeper:
        (candidate,) = await sweeper.trackings.find_sweep_candidates(now, CONFIG.offline_after)
        events = candidate.sweep(now, CONFIG, POLICIES)
        await sweeper.trackings.save_many([candidate], events)
        waiting = asyncio.create_task(consume())
        await asyncio.sleep(BLOCK_PROBE_S)
        assert not waiting.done()  # blocked on the row lock
        await sweeper.commit()

    consumed = await asyncio.wait_for(waiting, QUERY_TIMEOUT_S)
    changes = [e for e in consumed if isinstance(e, VehicleStateChanged)]
    assert [(e.previous_status, e.status) for e in changes] == [
        (VehicleStatus.OFFLINE, VehicleStatus.MOVING)  # it saw the sweeper's `offline`
    ]
    assert rows(database, "SELECT status, last_seen_at FROM fleet.vehicle_state") == [
        ("moving", T0 + timedelta(seconds=360))
    ]


async def test_only_one_sweeper_runs_at_a_time(pool: asyncpg.Pool) -> None:
    silent = new_tracking()
    await _save(pool, silent, apply_points(silent, [make_point(0)]))
    now = ReceivedTime(T0 + timedelta(minutes=6))
    first, second = _uow(pool), _uow(pool)

    async with first, second:
        mine = await first.trackings.find_sweep_candidates(now, CONFIG.offline_after)
        other = await second.trackings.find_sweep_candidates(now, CONFIG.offline_after)

    assert [t.vehicle_id for t in mine] == [vehicle_id(1)]
    assert other == []


async def test_sweep_candidates_are_the_silent_and_the_open_stops_but_not_the_rest(
    pool: asyncpg.Pool,
) -> None:
    now = ReceivedTime(T0 + timedelta(minutes=20))
    # 1: silent for 20 min -> offline candidate.
    silent = new_tracking(1)
    await _save(pool, silent, apply_points(silent, [make_point(0)]))
    # 2: recent, with an open stop (alerted or not: the aggregate decides) -> candidate.
    stopped = new_tracking(2)
    points = [make_point(30 * n, vehicle=2, speed=1.0) for n in range(0, 41)]  # 20 min of stop
    await _save(
        pool, stopped, apply_points(stopped, points[:-1])
    )  # last one not applied: no alert yet
    # 3: recent and moving -> not a candidate.
    moving = new_tracking(3)
    await _save(pool, moving, apply_points(moving, [make_point(19 * 60, vehicle=3)]))

    uow = _uow(pool)
    async with uow:
        found = await uow.trackings.find_sweep_candidates(now, CONFIG.offline_after)

    assert [t.vehicle_id for t in found] == [vehicle_id(1), vehicle_id(2)]


async def test_an_unreachable_database_is_reported_as_unavailable(pool: asyncpg.Pool) -> None:
    uow = _uow(pool)
    await pool.close()

    with pytest.raises(StoreUnavailable):
        async with uow:
            await uow.trackings.get_many([vehicle_id(1)])


async def test_data_the_database_refuses_is_reported_as_rejected(pool: asyncpg.Pool) -> None:
    tracking = new_tracking()
    unknown_zone = ZoneRef(ZoneId(uuid.UUID(int=555)), "Nowhere", ZoneType.CRITICAL)
    events = apply_points(tracking, stopped_critical_points(STOP_MINUTES - 5), zone=unknown_zone)

    with pytest.raises(StoreConflict) as raised:  # a conflict: a zone reseeded under the batch
        await _save(pool, tracking, events)

    assert raised.value.sqlstate == "23503"  # foreign key: the zone does not exist


async def test_sweep_candidates_leave_out_offline_vehicles_and_are_limited_oldest_first(
    pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = ReceivedTime(T0 + timedelta(minutes=30))
    for number, seconds in ((1, 120), (2, 60), (3, 0)):  # all silent; vehicle 3 the oldest
        tracking = new_tracking(number)
        await _save(pool, tracking, apply_points(tracking, [make_point(seconds, vehicle=number)]))
    gone = await _load(pool, 3)
    await _save(pool, gone, gone.sweep(now, CONFIG, POLICIES))  # vehicle 3 is offline now
    monkeypatch.setattr(repository, "SWEEP_CANDIDATE_LIMIT", 1)

    uow = _uow(pool)
    async with uow:
        found = await uow.trackings.find_sweep_candidates(now, CONFIG.offline_after)

    assert [t.vehicle_id for t in found] == [vehicle_id(2)]


def _insert_state(database: TestDatabase, number: int, status: str) -> None:
    """A stored state no valid aggregate could have written (bypasses the domain)."""
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.vehicle_state (vehicle_id, last_location, last_seen_at, "
            "last_received_at, status) "
            "VALUES (%s, ST_GeogFromText('SRID=4326;POINT(-74.08 4.65)'), %s, %s, %s)",
            (vehicle_id(number).value, T0, T0, status),
        )


async def test_a_stored_state_that_breaks_an_invariant_is_rejected_as_data(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    _insert_state(database, 1, "stopped")  # stopped, but no open stop row

    with pytest.raises(StoreRejected) as raised:
        await _load(pool, 1)

    assert raised.value.sqlstate == INVALID_STORED_STATE


async def test_the_sweeper_leaves_out_a_vehicle_with_an_invalid_state_and_keeps_sweeping(
    pool: asyncpg.Pool, database: TestDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    _insert_state(database, 1, "stopped")
    healthy = new_tracking(2)
    await _save(pool, healthy, apply_points(healthy, [make_point(0, vehicle=2)]))
    now = ReceivedTime(T0 + timedelta(minutes=6))

    uow = _uow(pool)
    with caplog.at_level("ERROR"):
        async with uow:
            found = await uow.trackings.find_sweep_candidates(now, CONFIG.offline_after)

    assert [t.vehicle_id for t in found] == [vehicle_id(2)]
    assert any("sweep_candidate_excluded" in record.getMessage() for record in caplog.records)


async def test_two_consumers_creating_the_same_new_vehicle_do_not_both_start_from_scratch(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    first, second = _uow(pool), _uow(pool)
    stop_points = stopped_critical_points(STOP_MINUTES - 15)  # 6 min of stop, from T0
    batch_one = new_tracking()

    async def rival() -> VehicleTracking:
        async with second:  # sees no state yet; must wait for the first one
            loaded = (await second.trackings.get_many([vehicle_id(1)]))[vehicle_id(1)]
            events = apply_points(loaded, [make_point(900, speed=1.0)])
            await second.trackings.save_many([loaded], events)
            await second.commit()
        return loaded

    async with first:
        await first.trackings.get_many([vehicle_id(1)])  # takes the creation lock
        waiting = asyncio.create_task(rival())
        await asyncio.sleep(BLOCK_PROBE_S)
        assert not waiting.done()  # blocked: it must not create a rival initial aggregate
        events = apply_points(batch_one, stop_points)
        await first.trackings.save_many([batch_one], events)
        await first.commit()

    seen_by_rival = await asyncio.wait_for(waiting, QUERY_TIMEOUT_S)
    assert seen_by_rival.status is not None  # it read the first state after waiting
    assert rows(database, "SELECT count(*) FROM fleet.stops") == [(1,)]
    assert rows(database, "SELECT count(*) FROM fleet.stops WHERE ended_at IS NULL") == [(1,)]
