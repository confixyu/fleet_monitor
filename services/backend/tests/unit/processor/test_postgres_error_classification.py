"""R5: `PostgresTelemetryHistory` sorts database errors into retryable, persistent and fatal."""

import uuid
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest

from fleet.processor.domain.errors import StoreConflict, StoreRejected, StoreUnavailable
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from fleet.processor.infrastructure.postgres_errors import translate_database_errors
from fleet.processor.infrastructure.postgres_telemetry_history import PostgresTelemetryHistory

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
POINT = TelemetryPoint(
    event_id=uuid.UUID(int=1),
    vehicle_id=VehicleId(uuid.UUID(int=2)),
    device_id=DeviceId(uuid.UUID(int=3)),
    recorded_at=EventTime(NOW),
    received_at=ReceivedTime(NOW),
    position=GeoPoint(4.6533, -74.0836),
    accuracy_m=8.5,
    speed_kmh=0.5,
    heading_deg=182.0,
    battery_pct=76,
)


class _Connection:
    def __init__(self, error: BaseException) -> None:
        self._error = error

    async def execute(self, *args: Any, **kwargs: Any) -> str:
        raise self._error


class _Acquire:
    def __init__(self, error: BaseException) -> None:
        self._connection = _Connection(error)

    async def __aenter__(self) -> _Connection:
        return self._connection

    async def __aexit__(self, *exc: object) -> None:
        return None


class FailingPool:
    """Stands in for `asyncpg.Pool`: every statement raises `error`."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    def acquire(self, *, timeout: float) -> _Acquire:
        return _Acquire(self._error)


def _history(error: BaseException) -> PostgresTelemetryHistory:
    return PostgresTelemetryHistory(FailingPool(error), timeout_s=1.0)  # type: ignore[arg-type]


RETRYABLE = [
    pytest.param(asyncpg.SerializationError(), id="40-serialization"),
    pytest.param(asyncpg.DeadlockDetectedError(), id="40-deadlock"),
    pytest.param(asyncpg.TooManyConnectionsError(), id="53-too-many-connections"),
    pytest.param(asyncpg.DiskFullError(), id="53-disk-full"),
    pytest.param(asyncpg.QueryCanceledError(), id="57-statement-timeout"),
    pytest.param(asyncpg.AdminShutdownError(), id="57-admin-shutdown"),
    pytest.param(asyncpg.CannotConnectNowError(), id="57-cannot-connect-now"),
    pytest.param(asyncpg.ConnectionDoesNotExistError(), id="08-connection-lost"),
    pytest.param(asyncpg.ConnectionFailureError(), id="08-connection-failure"),
    pytest.param(asyncpg.InterfaceError("connection is closed"), id="interface-error"),
    pytest.param(ConnectionResetError(), id="os-connection-reset"),
    pytest.param(TimeoutError(), id="timeout"),
]

PERSISTENT = [
    pytest.param(asyncpg.InvalidTextRepresentationError(), "22P02", id="22-invalid-text"),
    pytest.param(asyncpg.NumericValueOutOfRangeError(), "22003", id="22-out-of-range"),
    pytest.param(asyncpg.DataError(), "22000", id="22-data-error"),
    pytest.param(asyncpg.NotNullViolationError(), "23502", id="23-not-null"),
    pytest.param(asyncpg.ForeignKeyViolationError(), "23503", id="23-foreign-key"),
    pytest.param(asyncpg.CheckViolationError(), "23514", id="23-check"),
    pytest.param(asyncpg.UniqueViolationError(), "23505", id="23-unique"),
]


@pytest.mark.parametrize("error", RETRYABLE)
async def test_retryable_errors_become_store_unavailable(error: BaseException) -> None:
    with pytest.raises(StoreUnavailable):
        await _history(error).append_many([POINT])


@pytest.mark.parametrize(("error", "sqlstate"), PERSISTENT)
async def test_persistent_data_errors_become_store_rejected_with_their_sqlstate(
    error: BaseException, sqlstate: str
) -> None:
    with pytest.raises(StoreRejected) as raised:
        await _history(error).append_many([POINT])

    assert raised.value.sqlstate == sqlstate


@pytest.mark.parametrize(
    "error",
    [asyncpg.InsufficientPrivilegeError(), asyncpg.UndefinedTableError(), RuntimeError("bug")],
    ids=["42-privilege", "42-missing-table", "bug"],
)
async def test_configuration_and_programming_errors_still_surface(error: BaseException) -> None:
    with pytest.raises(type(error)):
        await _history(error).append_many([POINT])


def _violation(error_class: type[asyncpg.PostgresError], table: str) -> asyncpg.PostgresError:
    return error_class.new({"C": error_class.sqlstate, "t": table, "M": "violation"})


def _translated(error: BaseException) -> StoreRejected:
    with pytest.raises(StoreRejected) as raised, translate_database_errors():
        raise error
    return raised.value


@pytest.mark.parametrize("table", ["vehicle_state", "stops", "alerts", "outbox"])
@pytest.mark.parametrize(
    "error_class", [asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError]
)
def test_a_unique_or_foreign_key_violation_of_the_state_is_a_conflict_worth_retrying(
    error_class: type[asyncpg.PostgresError], table: str
) -> None:
    translated = _translated(_violation(error_class, table))

    assert isinstance(translated, StoreConflict)
    assert translated.sqlstate == error_class.sqlstate


@pytest.mark.parametrize(
    "error",
    [
        _violation(asyncpg.UniqueViolationError, "telemetry_points"),
        _violation(asyncpg.ForeignKeyViolationError, "telemetry_points"),
        _violation(asyncpg.NotNullViolationError, "vehicle_state"),
        _violation(asyncpg.CheckViolationError, "alerts"),
        _violation(asyncpg.InvalidTextRepresentationError, "stops"),
    ],
    ids=["history-unique", "history-fk", "state-not-null", "alerts-check", "state-class-22"],
)
def test_every_other_class_22_and_23_error_stays_a_plain_rejection(error: BaseException) -> None:
    translated = _translated(error)

    assert type(translated) is StoreRejected
