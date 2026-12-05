"""Reads the current fleet state and the open alerts with the read-only `fleet_api` role."""

from collections.abc import Sequence
from typing import Any

import asyncpg

from fleet.fleet_api.domain.values import AlertView, VehicleView, ZoneView

# `fleet.vehicle_state` is the read model: the hypertable is never queried from here.
_VEHICLES = """
SELECT s.vehicle_id, v.plate, s.status,
       ST_Y(s.last_location::geometry) AS lat, ST_X(s.last_location::geometry) AS lon,
       s.speed_kmh, s.last_seen_at, s.stopped_since,
       z.id AS zone_id, z.name AS zone_name, z.zone_type
FROM fleet.vehicle_state s
JOIN fleet.vehicles v ON v.id = s.vehicle_id
LEFT JOIN fleet.zones z ON z.id = s.current_zone_id
ORDER BY v.plate
"""

# The limit is bound as a parameter and was range-checked by the route.
_OPEN_ALERTS = """
SELECT a.id, a.alert_type, a.severity, a.vehicle_id, v.plate, a.triggered_at,
       z.id AS zone_id, z.name AS zone_name, z.zone_type
FROM fleet.alerts a
JOIN fleet.vehicles v ON v.id = a.vehicle_id
LEFT JOIN fleet.zones z ON z.id = a.zone_id
WHERE a.status = 'open'
ORDER BY a.triggered_at DESC
LIMIT $1
"""


def _zone(row: asyncpg.Record) -> ZoneView | None:
    if row["zone_id"] is None:
        return None
    return ZoneView(row["zone_id"], row["zone_name"], row["zone_type"])


def _alert_message(plate: str, zone: ZoneView | None) -> str:
    """The stop duration is not readable by this role, so the text names only plate and zone."""
    if zone is None:
        return f"Vehicle {plate} has an open prolonged-stop alert"
    return f"Vehicle {plate} has a prolonged stop in {zone.zone_type} zone {zone.name}"


class PostgresFleetReadRepository:
    def __init__(self, pool: asyncpg.Pool, timeout_s: float) -> None:
        self._pool = pool
        self._timeout_s = timeout_s

    async def list_vehicles(self) -> Sequence[VehicleView]:
        rows: Sequence[Any] = await self._pool.fetch(_VEHICLES, timeout=self._timeout_s)
        return [
            VehicleView(
                vehicle_id=row["vehicle_id"],
                plate=row["plate"],
                status=row["status"],
                lat=row["lat"],
                lon=row["lon"],
                speed_kmh=row["speed_kmh"],
                last_seen_at=row["last_seen_at"],
                stopped_since=row["stopped_since"],
                zone=_zone(row),
            )
            for row in rows
        ]

    async def list_open_alerts(self, limit: int) -> Sequence[AlertView]:
        rows: Sequence[Any] = await self._pool.fetch(_OPEN_ALERTS, limit, timeout=self._timeout_s)
        alerts = []
        for row in rows:
            zone = _zone(row)
            alerts.append(
                AlertView(
                    id=row["id"],
                    alert_type=row["alert_type"],
                    severity=row["severity"],
                    vehicle_id=row["vehicle_id"],
                    plate=row["plate"],
                    zone=zone,
                    triggered_at=row["triggered_at"],
                    message=_alert_message(row["plate"], zone),
                )
            )
        return alerts
