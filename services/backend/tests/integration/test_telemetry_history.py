"""PostgresTelemetryHistory against a real TimescaleDB with the `processor_rw` role."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone

import asyncpg
import psycopg
import pytest

from fleet.processor.domain.errors import HistoryUnavailable
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from fleet.processor.infrastructure.postgres_telemetry_history import PostgresTelemetryHistory
from tests.integration.conftest import TestDatabase
from tests.integration.db_tools import upgrade

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 5, 10, 0, 0, 123456, tzinfo=UTC)
PROCESSOR_PASSWORD = "processor-secret"  # noqa: S105
QUERY_TIMEOUT_S = 10.0


def _point(vehicle: int = 1, seconds: int = 0, **overrides: object) -> TelemetryPoint:
    fields: dict[str, object] = {
        "event_id": uuid.uuid4(),
        "vehicle_id": VehicleId(uuid.UUID(int=vehicle)),
        "device_id": DeviceId(uuid.UUID(int=1000 + vehicle)),
        "recorded_at": EventTime(T0 + timedelta(seconds=seconds)),
        "received_at": ReceivedTime(T0 + timedelta(seconds=seconds + 2)),
        "position": GeoPoint(4.6533, -74.0836),
        "accuracy_m": 8.5,
        "speed_kmh": 0.5,
        "heading_deg": 182.0,
        "battery_pct": 76,
    }
    fields.update(overrides)
    return TelemetryPoint(**fields)  # type: ignore[arg-type]


@pytest.fixture
async def pool(database: TestDatabase) -> AsyncIterator[asyncpg.Pool]:
    upgrade(database.sqlalchemy_url())
    bootstrap_roles(database.conninfo(), {"processor_rw": PROCESSOR_PASSWORD})
    connection_pool = await asyncpg.create_pool(
        host=database.server.host,
        port=database.server.port,
        database=database.name,
        user="processor_rw",
        password=PROCESSOR_PASSWORD,
        min_size=1,
        max_size=2,
    )
    assert connection_pool is not None
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


def _rows(database: TestDatabase, query: str) -> list[tuple[object, ...]]:
    with psycopg.connect(database.conninfo()) as connection:
        return connection.execute(query).fetchall()  # type: ignore[call-overload,no-any-return]


async def test_the_same_batch_twice_leaves_one_row_per_point(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)
    batch = [_point(1, 0), _point(1, 5), _point(2, 0)]

    first = await history.append_many(batch)
    second = await history.append_many(batch)

    assert (first, second) == (3, 0)
    assert _rows(database, "SELECT count(*) FROM telemetry.telemetry_points") == [(3,)]


async def test_a_duplicate_inside_the_batch_is_stored_once(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)

    inserted = await history.append_many([_point(1, 0), _point(1, 0)])

    assert inserted == 1
    assert _rows(database, "SELECT count(*) FROM telemetry.telemetry_points") == [(1,)]


async def test_event_time_and_received_time_are_kept_apart_in_utc(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)
    bogota = timezone(timedelta(hours=-5))
    recorded = datetime(2026, 12, 5, 5, 0, 0, 123456, tzinfo=bogota)  # 10:00:00.123456Z
    received = datetime(2026, 12, 5, 10, 0, 2, 654321, tzinfo=UTC)
    point = _point(recorded_at=EventTime(recorded), received_at=ReceivedTime(received))

    await history.append_many([point])

    rows = _rows(
        database,
        "SELECT recorded_at, received_at, "
        "to_char(recorded_at AT TIME ZONE 'UTC', 'HH24:MI:SS.US') "
        "FROM telemetry.telemetry_points",
    )
    assert rows == [(recorded, received, "10:00:00.123456")]


async def test_every_field_is_stored(pool: asyncpg.Pool, database: TestDatabase) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)
    point = _point()

    await history.append_many([point])

    rows = _rows(
        database,
        "SELECT vehicle_id, device_id, event_id, ST_Y(location::geometry), "
        "ST_X(location::geometry), ST_SRID(location::geometry), accuracy_m, speed_kmh, "
        "heading_deg, battery_pct FROM telemetry.telemetry_points",
    )
    assert rows == [
        (
            point.vehicle_id.value,
            point.device_id.value,
            point.event_id,
            4.6533,
            -74.0836,
            4326,
            8.5,
            0.5,
            182.0,
            76,
        )
    ]


async def test_optional_fields_are_stored_as_null(
    pool: asyncpg.Pool, database: TestDatabase
) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)

    await history.append_many(
        [_point(accuracy_m=None, speed_kmh=None, heading_deg=None, battery_pct=None)]
    )

    rows = _rows(
        database,
        "SELECT accuracy_m, speed_kmh, heading_deg, battery_pct FROM telemetry.telemetry_points",
    )
    assert rows == [(None, None, None, None)]


async def test_an_unreachable_database_raises_history_unavailable(pool: asyncpg.Pool) -> None:
    history = PostgresTelemetryHistory(pool, QUERY_TIMEOUT_S)
    await pool.close()

    with pytest.raises(HistoryUnavailable):
        await history.append_many([_point()])
