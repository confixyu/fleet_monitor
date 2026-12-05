"""Repository of the `VehicleTracking` aggregate: its state, stops and alerts travel together.

Runs inside the transaction of `PostgresUnitOfWork`. Rows are locked with `FOR UPDATE` ordered by
`vehicle_id`, so the consumer and the sweeper serialize per vehicle and never deadlock on each
other (design decision 4). SQL is parametrized and writes use `unnest` (one round trip each).
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import asyncpg

from fleet.processor.domain.errors import (
    INVALID_STORED_STATE,
    STATE_NOT_WRITTEN,
    InconsistentTracking,
    StoreRejected,
)
from fleet.processor.domain.events import AlertRaised, DomainEvent, StopEnded, StopStarted
from fleet.processor.domain.tracking import Observation, OpenStop, StopCandidate, VehicleTracking
from fleet.processor.domain.values import (
    AlertType,
    EventTime,
    GeoPoint,
    Plate,
    ReceivedTime,
    StopId,
    VehicleId,
    VehicleStatus,
    ZoneId,
    ZoneRef,
    ZoneType,
)
from fleet.processor.infrastructure.postgres_errors import (
    DatabaseConnection,
    translate_database_errors,
)
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)

# Key of the transaction-level advisory lock that keeps a single sweeper active. The relay uses
# another key: both locks are independent.
SWEEP_ADVISORY_LOCK_KEY = 7_310_001
# Most vehicles one sweep cycle locks. The same figure as the most one consumer batch locks
# (500 records, design decision 11): the sweeper holds no more row locks than a consumer. At
# 500 per 30 s cycle a fleet of 5,000 open-stop or silent vehicles is covered in 5 minutes.
SWEEP_CANDIDATE_LIMIT = 500

_PLATES = "SELECT id, plate FROM fleet.vehicles WHERE id = ANY($1::uuid[])"

# `FOR UPDATE OF s` locks only the state rows; the zone join is the nullable side of an outer join.
_STATES = """
SELECT s.vehicle_id, s.status,
       ST_Y(s.last_location::geometry) AS lat, ST_X(s.last_location::geometry) AS lon,
       s.last_seen_at, s.last_received_at, s.speed_kmh,
       ST_Y(s.stop_anchor::geometry) AS anchor_lat, ST_X(s.stop_anchor::geometry) AS anchor_lon,
       s.stop_candidate_since AS candidate_since,
       z.id AS zone_id, z.name AS zone_name, z.zone_type
FROM fleet.vehicle_state s
LEFT JOIN fleet.zones z ON z.id = s.current_zone_id
WHERE s.vehicle_id = ANY($1::uuid[])
ORDER BY s.vehicle_id
FOR UPDATE OF s
"""

_OPEN_STOPS = """
SELECT st.vehicle_id, st.id, ST_Y(st.location::geometry) AS lat,
       ST_X(st.location::geometry) AS lon, st.started_at,
       z.id AS zone_id, z.name AS zone_name, z.zone_type,
       ARRAY(SELECT a.alert_type FROM fleet.alerts a WHERE a.stop_id = st.id) AS raised
FROM fleet.stops st
LEFT JOIN fleet.zones z ON z.id = st.zone_id
WHERE st.vehicle_id = ANY($1::uuid[]) AND st.ended_at IS NULL
"""

# The WHERE clause is defense in depth for "the state only advances" (I1): the aggregate was
# loaded under lock, so a regression would mean a bug. `<=` lets the sweeper change the status
# without a new reading.
_UPSERT_STATES = """
INSERT INTO fleet.vehicle_state (
    vehicle_id, last_location, last_seen_at, last_received_at, speed_kmh, status,
    stopped_since, stop_anchor, stop_candidate_since, current_zone_id, updated_at
)
SELECT s.vehicle_id, ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326)::geography,
       s.last_seen_at, s.last_received_at, s.speed_kmh, s.status, s.stopped_since,
       ST_SetSRID(ST_MakePoint(s.anchor_lon, s.anchor_lat), 4326)::geography,
       s.candidate_since, s.zone_id, now()
FROM unnest(
    $1::uuid[], $2::float8[], $3::float8[], $4::timestamptz[], $5::timestamptz[], $6::real[],
    $7::text[], $8::timestamptz[], $9::float8[], $10::float8[], $11::timestamptz[], $12::uuid[]
) AS s(
    vehicle_id, lat, lon, last_seen_at, last_received_at, speed_kmh, status, stopped_since,
    anchor_lat, anchor_lon, candidate_since, zone_id
)
ON CONFLICT (vehicle_id) DO UPDATE SET
    last_location = EXCLUDED.last_location,
    last_seen_at = EXCLUDED.last_seen_at,
    last_received_at = EXCLUDED.last_received_at,
    speed_kmh = EXCLUDED.speed_kmh,
    status = EXCLUDED.status,
    stopped_since = EXCLUDED.stopped_since,
    stop_anchor = EXCLUDED.stop_anchor,
    stop_candidate_since = EXCLUDED.stop_candidate_since,
    current_zone_id = EXCLUDED.current_zone_id,
    updated_at = EXCLUDED.updated_at
WHERE fleet.vehicle_state.last_seen_at <= EXCLUDED.last_seen_at
RETURNING vehicle_id
"""

# Closing goes before opening: the unique index allows one open stop per vehicle (I2).
_CLOSE_STOPS = """
UPDATE fleet.stops st SET ended_at = e.ended_at
FROM unnest($1::uuid[], $2::timestamptz[]) AS e(id, ended_at)
WHERE st.id = e.id AND st.ended_at IS NULL
"""

_OPEN_STOP_ROWS = """
INSERT INTO fleet.stops (id, vehicle_id, zone_id, location, started_at, ended_at)
SELECT s.id, s.vehicle_id, s.zone_id, ST_SetSRID(ST_MakePoint(s.lon, s.lat), 4326)::geography,
       s.started_at, s.ended_at
FROM unnest(
    $1::uuid[], $2::uuid[], $3::uuid[], $4::float8[], $5::float8[], $6::timestamptz[],
    $7::timestamptz[]
) AS s(id, vehicle_id, zone_id, lat, lon, started_at, ended_at)
ON CONFLICT (id) DO NOTHING
"""

# I3 in depth: one alert per (type, stop), so a reprocessed batch inserts nothing.
_INSERT_ALERTS = """
INSERT INTO fleet.alerts (id, alert_type, severity, vehicle_id, stop_id, zone_id, triggered_at)
SELECT a.id, a.alert_type, a.severity, a.vehicle_id, a.stop_id, a.zone_id, a.triggered_at
FROM unnest(
    $1::uuid[], $2::text[], $3::text[], $4::uuid[], $5::uuid[], $6::uuid[], $7::timestamptz[]
) AS a(id, alert_type, severity, vehicle_id, stop_id, zone_id, triggered_at)
ON CONFLICT (alert_type, stop_id) DO NOTHING
"""

# A neutral superset: not offline, and silent or with an open stop. It repeats no alert rule
# (the aggregate decides). Oldest reception first, so the silent ones are served before a
# `LIMIT` cuts the rest. `SKIP LOCKED` leaves the rows a consumer holds for the next cycle.
_SWEEP_CANDIDATES = """
SELECT s.vehicle_id
FROM fleet.vehicle_state s
WHERE s.status <> 'offline'
  AND (
      s.last_received_at < $1::timestamptz - $2::interval
      OR EXISTS (
          SELECT 1 FROM fleet.stops st WHERE st.vehicle_id = s.vehicle_id AND st.ended_at IS NULL
      )
  )
ORDER BY s.last_received_at
LIMIT $3
FOR UPDATE OF s SKIP LOCKED
"""

# Two consumers can both see a new vehicle without state (a rebalance): the second one waits
# on this lock and then reads what the first one wrote. Taken in `vehicle_id` order.
_LOCK_NEW_VEHICLES = """
SELECT pg_advisory_xact_lock(hashtext(v.id::text))
FROM (SELECT unnest($1::uuid[]) AS id ORDER BY 1) AS v
"""


def _zone_of(row: asyncpg.Record) -> ZoneRef | None:
    if row["zone_id"] is None:
        return None
    return ZoneRef(ZoneId(row["zone_id"]), row["zone_name"], ZoneType(row["zone_type"]))


def _candidate_of(row: asyncpg.Record) -> StopCandidate | None:
    anchor_known, since_known = row["anchor_lat"] is not None, row["candidate_since"] is not None
    if anchor_known != since_known:
        raise InconsistentTracking("a stop candidate needs both its anchor and its start")
    if row["anchor_lat"] is None:
        return None
    return StopCandidate(
        GeoPoint(row["anchor_lat"], row["anchor_lon"]), EventTime(row["candidate_since"])
    )


def _open_stop_of(row: asyncpg.Record | None) -> OpenStop | None:
    if row is None:
        return None
    return OpenStop(
        id=StopId(row["id"]),
        anchor=GeoPoint(row["lat"], row["lon"]),
        started_at=EventTime(row["started_at"]),
        zone=_zone_of(row),
        raised=frozenset(AlertType(alert_type) for alert_type in row["raised"]),
    )


def _tracking_of(row: asyncpg.Record, plate: str, stop: asyncpg.Record | None) -> VehicleTracking:
    observation = Observation(
        status=VehicleStatus(row["status"]),
        location=GeoPoint(row["lat"], row["lon"]),
        seen_at=EventTime(row["last_seen_at"]),
        received_at=ReceivedTime(row["last_received_at"]),
        speed_kmh=row["speed_kmh"],
        zone=_zone_of(row),
    )
    return VehicleTracking.restore(
        VehicleId(row["vehicle_id"]),
        Plate(plate),
        observation,
        _candidate_of(row),
        _open_stop_of(stop),
    )


@dataclass(slots=True)
class _Rows:
    """What the database holds about some vehicles, as it came."""

    plates: dict[uuid.UUID, str]
    states: dict[uuid.UUID, asyncpg.Record]
    stops: dict[uuid.UUID, asyncpg.Record]


class PostgresVehicleTrackingRepository:
    def __init__(self, connection: DatabaseConnection, timeout_s: float) -> None:
        self._connection = connection
        self._timeout_s = timeout_s

    async def get_many(self, vehicle_ids: Sequence[VehicleId]) -> dict[VehicleId, VehicleTracking]:
        with translate_database_errors():
            rows = await self._fetch_rows([v.value for v in vehicle_ids])
            fresh = sorted(raw_id for raw_id in rows.plates if raw_id not in rows.states)
            if fresh:
                await self._lock_new_vehicles(fresh, rows)
            return self._rehydrate(rows, skip_invalid=False)

    async def save_many(
        self, trackings: Sequence[VehicleTracking], events: Sequence[DomainEvent]
    ) -> None:
        with translate_database_errors():
            await self._upsert_states(trackings)
            await self._close_stops([e for e in events if isinstance(e, StopEnded)])
            await self._open_stops(events)
            await self._insert_alerts([e for e in events if isinstance(e, AlertRaised)])

    async def find_sweep_candidates(
        self, now: ReceivedTime, offline_after: timedelta
    ) -> list[VehicleTracking]:
        with translate_database_errors():
            acquired = await self._connection.fetchval(
                "SELECT pg_try_advisory_xact_lock($1)",
                SWEEP_ADVISORY_LOCK_KEY,
                timeout=self._timeout_s,
            )
            if not acquired:
                return []  # another instance is sweeping
            locked = await self._connection.fetch(
                _SWEEP_CANDIDATES,
                now.value,
                offline_after,
                SWEEP_CANDIDATE_LIMIT,
                timeout=self._timeout_s,
            )
            if not locked:
                return []
            rows = await self._fetch_rows([row["vehicle_id"] for row in locked])
            return list(self._rehydrate(rows, skip_invalid=True).values())

    async def _fetch_rows(self, ids: list[uuid.UUID]) -> _Rows:
        fetch, timeout = self._connection.fetch, self._timeout_s
        return _Rows(
            plates={row["id"]: row["plate"] for row in await fetch(_PLATES, ids, timeout=timeout)},
            states={row["vehicle_id"]: row for row in await fetch(_STATES, ids, timeout=timeout)},
            stops={
                row["vehicle_id"]: row for row in await fetch(_OPEN_STOPS, ids, timeout=timeout)
            },
        )

    async def _lock_new_vehicles(self, fresh: list[uuid.UUID], rows: _Rows) -> None:
        """Serialize the creation of the first state, then read again what a rival committed."""
        await self._connection.execute(_LOCK_NEW_VEHICLES, fresh, timeout=self._timeout_s)
        again = await self._fetch_rows(fresh)
        rows.states.update(again.states)
        rows.stops.update(again.stops)

    @staticmethod
    def _rehydrate(rows: _Rows, *, skip_invalid: bool) -> dict[VehicleId, VehicleTracking]:
        """Aggregates in `vehicle_id` order. A stored state that breaks the invariants is a
        data error: it rejects the batch, or (the sweeper) leaves just that vehicle out."""
        loaded: dict[VehicleId, VehicleTracking] = {}
        for raw_id, plate in sorted(rows.plates.items()):
            vehicle_id = VehicleId(raw_id)
            try:
                state = rows.states.get(raw_id)
                loaded[vehicle_id] = (
                    VehicleTracking.initial(vehicle_id, Plate(plate))
                    if state is None
                    else _tracking_of(state, plate, rows.stops.get(raw_id))
                )
            except (ValueError, InconsistentTracking) as error:  # InvalidValue is a ValueError
                if not skip_invalid:
                    raise StoreRejected(INVALID_STORED_STATE) from error
                log_event(
                    logger,
                    "sweep_candidate_excluded",
                    level=logging.ERROR,
                    vehicle_id=str(raw_id),
                    error_type=type(error).__name__,
                )
        return loaded

    async def _upsert_states(self, trackings: Sequence[VehicleTracking]) -> None:
        # A vehicle that was never observed has no state row to write.
        columns = [row for row in map(_state_columns, trackings) if row is not None]
        if not columns:
            return
        written = await self._connection.fetch(
            _UPSERT_STATES,
            *(list(column) for column in zip(*columns, strict=True)),
            timeout=self._timeout_s,
        )
        if len(written) != len(columns):
            # The guard dropped a state: the store holds a newer one than the aggregate that was
            # loaded under lock. Nothing else of this transaction may be written.
            raise StoreRejected(STATE_NOT_WRITTEN)

    async def _close_stops(self, ended: Sequence[StopEnded]) -> None:
        if not ended:
            return
        await self._connection.execute(
            _CLOSE_STOPS,
            [e.stop_id.value for e in ended],
            [e.ended_at.value for e in ended],
            timeout=self._timeout_s,
        )

    async def _open_stops(self, events: Sequence[DomainEvent]) -> None:
        started = [e for e in events if isinstance(e, StopStarted)]
        if not started:
            return
        # A stop that also ended in this batch is stored already closed.
        ended_at = {e.stop_id: e.ended_at for e in events if isinstance(e, StopEnded)}
        await self._connection.execute(
            _OPEN_STOP_ROWS,
            [e.stop_id.value for e in started],
            [e.vehicle_id.value for e in started],
            [e.zone.id.value if e.zone else None for e in started],
            [e.anchor.lat for e in started],
            [e.anchor.lon for e in started],
            [e.started_at.value for e in started],
            [ended_at[e.stop_id].value if e.stop_id in ended_at else None for e in started],
            timeout=self._timeout_s,
        )

    async def _insert_alerts(self, alerts: Sequence[AlertRaised]) -> None:
        if not alerts:
            return
        await self._connection.execute(
            _INSERT_ALERTS,
            [a.alert_id.value for a in alerts],
            [a.alert_type.value for a in alerts],
            [a.severity.value for a in alerts],
            [a.vehicle_id.value for a in alerts],
            [a.stop_id.value for a in alerts],
            [a.zone.id.value for a in alerts],
            [a.triggered_at.value for a in alerts],
            timeout=self._timeout_s,
        )


def _state_columns(tracking: VehicleTracking) -> tuple[Any, ...] | None:
    """One value per `_UPSERT_STATES` array, or `None` for a vehicle never observed."""
    location, status = tracking.last_location, tracking.status
    seen, received = tracking.last_seen_at, tracking.last_received_at
    if location is None or status is None or seen is None or received is None:
        return None
    candidate, since = tracking.candidate, tracking.stopped_since
    return (
        tracking.vehicle_id.value,
        location.lat,
        location.lon,
        seen.value,
        received.value,
        tracking.speed_kmh,
        status.value,
        since.value if since else None,
        candidate.anchor.lat if candidate else None,
        candidate.anchor.lon if candidate else None,
        candidate.since.value if candidate else None,
        tracking.current_zone.id.value if tracking.current_zone else None,
    )
