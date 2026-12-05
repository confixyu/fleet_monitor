"""Helpers of the tracking integration tests: a migrated database, roles, vehicles and zones."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import psycopg

from fleet.processor.domain.events import DomainEvent
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import ZoneRef
from tests.integration.conftest import TestDatabase
from tests.integration.db_tools import upgrade
from tests.support.tracking import CONFIG, CRITICAL, POLICIES, vehicle_id

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path

PROCESSOR_PASSWORD = "processor-secret"  # noqa: S105 - throwaway database
QUERY_TIMEOUT_S = 10.0
# Half-side of the square zones, in degrees (about 550 m): big enough to hold a test position.
ZONE_HALF_SIDE_DEG = 0.005


@asynccontextmanager
async def processor_pool(
    database: TestDatabase, vehicles: int = 3, max_size: int = 4
) -> AsyncIterator[asyncpg.Pool]:
    """A pool for the `processor_rw` role on a migrated database with `vehicles` vehicles.

    Vehicle `n` has the id `UUID(int=n)` and the plate `ABC00n`, as `tests.support.tracking`.
    """
    upgrade(database.sqlalchemy_url())
    bootstrap_roles(database.conninfo(), {"processor_rw": PROCESSOR_PASSWORD})
    with psycopg.connect(database.conninfo()) as connection:
        for number in range(1, vehicles + 1):
            connection.execute(
                "INSERT INTO fleet.vehicles (id, plate) VALUES (%s, %s)",
                (vehicle_id(number).value, f"ABC{number:03d}"),
            )
    pool = await asyncpg.create_pool(
        host=database.server.host,
        port=database.server.port,
        database=database.name,
        user="processor_rw",
        password=PROCESSOR_PASSWORD,
        min_size=1,
        max_size=max_size,
    )
    assert pool is not None
    try:
        yield pool
    finally:
        await pool.close()


def insert_zone(database: TestDatabase, zone: ZoneRef, center: tuple[float, float]) -> None:
    """A square zone of about 1 km centred on `center` (lat, lon)."""
    lat, lon = center
    low_lat, high_lat = lat - ZONE_HALF_SIDE_DEG, lat + ZONE_HALF_SIDE_DEG
    low_lon, high_lon = lon - ZONE_HALF_SIDE_DEG, lon + ZONE_HALF_SIDE_DEG
    wkt = (
        f"POLYGON(({low_lon} {low_lat}, {high_lon} {low_lat}, {high_lon} {high_lat}, "
        f"{low_lon} {high_lat}, {low_lon} {low_lat}))"
    )
    with psycopg.connect(database.conninfo()) as connection:
        connection.execute(
            "INSERT INTO fleet.zones (id, name, zone_type, area) "
            "VALUES (%s, %s, %s, ST_GeogFromText(%s))",
            (zone.id.value, zone.name, zone.type.value, f"SRID=4326;{wkt}"),
        )


def rows(database: TestDatabase, query: str, params: Sequence[Any] = ()) -> list[tuple[Any, ...]]:
    with psycopg.connect(database.conninfo()) as connection:
        return connection.execute(query, params).fetchall()  # type: ignore[arg-type,no-any-return]


def apply_points(
    tracking: VehicleTracking,
    points: Sequence[TelemetryPoint],
    zone: ZoneRef | None = CRITICAL,
) -> list[DomainEvent]:
    """Apply the points in order, all inside `zone`, and return the events they produce."""
    events: list[DomainEvent] = []
    for point in points:
        events.extend(tracking.apply(point, [zone] if zone else [], CONFIG, POLICIES).events)
    return events
