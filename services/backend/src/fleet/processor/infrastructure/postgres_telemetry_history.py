"""Appends telemetry points to the TimescaleDB hypertable with one idempotent INSERT per batch."""

from collections.abc import Sequence

import asyncpg

from fleet.processor.domain.errors import HistoryRejected, HistoryUnavailable
from fleet.processor.domain.points import TelemetryPoint

# One round trip per batch (design decision 5). `ON CONFLICT DO NOTHING` has no conflict target
# on purpose: naming the key columns would require SELECT on the table, and `processor_rw` only
# holds INSERT on it (least privilege, D2). The only unique key of the table is the
# (vehicle_id, recorded_at) primary key, so the effect is the same.
_INSERT_BATCH = """
INSERT INTO telemetry.telemetry_points (
    vehicle_id, recorded_at, received_at, event_id, device_id,
    location, accuracy_m, speed_kmh, heading_deg, battery_pct
)
SELECT p.vehicle_id, p.recorded_at, p.received_at, p.event_id, p.device_id,
       ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography,
       p.accuracy_m, p.speed_kmh, p.heading_deg, p.battery_pct
FROM unnest(
    $1::uuid[], $2::timestamptz[], $3::timestamptz[], $4::uuid[], $5::uuid[],
    $6::float8[], $7::float8[], $8::real[], $9::real[], $10::real[], $11::smallint[]
) AS p(
    vehicle_id, recorded_at, received_at, event_id, device_id,
    lat, lon, accuracy_m, speed_kmh, heading_deg, battery_pct
)
ON CONFLICT DO NOTHING
"""

# SQLSTATE classes (first two characters) of the errors that go away by themselves, so the same
# batch is worth retrying: 08 connection exception, 40 transaction rollback (deadlock,
# serialization), 53 insufficient resources (too many connections, disk full) and 57 operator
# intervention (statement timeout, shutdown).
_RETRYABLE_CLASSES = frozenset({"08", "40", "53", "57"})
# Classes that depend on the data itself, so retrying the same batch fails forever: 22 data
# exception and 23 integrity constraint violation. The consumer pauses those partitions.
_PERSISTENT_CLASSES = frozenset({"22", "23"})
_SQLSTATE_CLASS_LENGTH = 2

# Failures that mean "the database is not there right now": the batch is worth retrying.
_UNAVAILABLE = (
    OSError,
    TimeoutError,
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    asyncpg.OperatorInterventionError,  # statement timeout, shutdown, not accepting connections
)


class PostgresTelemetryHistory:
    def __init__(self, pool: asyncpg.Pool, timeout_s: float) -> None:
        self._pool = pool
        self._timeout_s = timeout_s

    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        arguments = (
            [p.vehicle_id.value for p in points],
            [p.recorded_at.value for p in points],
            [p.received_at.value for p in points],
            [p.event_id for p in points],
            [p.device_id.value for p in points],
            [p.position.lat for p in points],
            [p.position.lon for p in points],
            [p.accuracy_m for p in points],
            [p.speed_kmh for p in points],
            [p.heading_deg for p in points],
            [p.battery_pct for p in points],
        )
        try:
            async with self._pool.acquire(timeout=self._timeout_s) as connection:
                status: str = await connection.execute(
                    _INSERT_BATCH, *arguments, timeout=self._timeout_s
                )
        except _UNAVAILABLE as exc:
            raise HistoryUnavailable("telemetry history is not reachable") from exc
        except asyncpg.PostgresError as exc:
            # Anything else that is not classified (for example class 42, a missing privilege or
            # table) is a bug or a misconfiguration: it surfaces and the process fails loudly.
            sqlstate_class = (exc.sqlstate or "")[:_SQLSTATE_CLASS_LENGTH]
            if sqlstate_class in _RETRYABLE_CLASSES:
                raise HistoryUnavailable("telemetry history failed transiently") from exc
            if sqlstate_class in _PERSISTENT_CLASSES:
                raise HistoryRejected(exc.sqlstate or sqlstate_class) from exc
            raise
        # asyncpg returns the command tag, for example "INSERT 0 3".
        return int(status.rsplit(" ", 1)[-1])
