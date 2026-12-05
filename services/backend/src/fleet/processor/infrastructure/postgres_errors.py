"""Sorts the failures of the Postgres adapters into the typed errors the consumer understands."""

from collections.abc import Iterator
from contextlib import contextmanager

import asyncpg
from asyncpg.pool import PoolConnectionProxy

from fleet.processor.domain.errors import StoreConflict, StoreRejected, StoreUnavailable

# What `pool.acquire()` hands out: the adapters accept it wherever they need a connection.
DatabaseConnection = asyncpg.Connection | PoolConnectionProxy

# SQLSTATE classes (first two characters) of the errors that go away by themselves, so the same
# batch is worth retrying: 08 connection exception, 40 transaction rollback (deadlock,
# serialization), 53 insufficient resources (too many connections, disk full) and 57 operator
# intervention (statement timeout, shutdown).
_RETRYABLE_CLASSES = frozenset({"08", "40", "53", "57"})
# Classes that depend on the data itself, so retrying the same batch fails forever: 22 data
# exception and 23 integrity constraint violation. The consumer pauses those partitions.
_PERSISTENT_CLASSES = frozenset({"22", "23"})
_SQLSTATE_CLASS_LENGTH = 2
# Unique (23505) and foreign key (23503) violations are, on the tracking tables, the footprint of
# a race and not of bad data: two consumers creating the same new vehicle during a rebalance, a
# zone reseeded under the batch. They are told apart by the table the server names in the error.
# The telemetry history is not here: its insert already ignores duplicates, so the same error
# there means a vehicle that does not exist, which no retry fixes.
_RACE_SQLSTATES = frozenset({"23505", "23503"})
_TRACKING_TABLES = frozenset({"vehicle_state", "stops", "alerts", "outbox"})

# Failures that mean "the database is not there right now": the batch is worth retrying.
_UNAVAILABLE = (
    OSError,
    TimeoutError,
    asyncpg.InterfaceError,
    asyncpg.PostgresConnectionError,
    asyncpg.OperatorInterventionError,  # statement timeout, shutdown, not accepting connections
)


@contextmanager
def translate_database_errors() -> Iterator[None]:
    """Raise `StoreUnavailable`, `StoreConflict` or `StoreRejected` for what the database reports.

    Anything else that is not classified (for example class 42, a missing privilege or table)
    is a bug or a misconfiguration: it surfaces and the process fails loudly.
    """
    try:
        yield
    except _UNAVAILABLE as exc:
        raise StoreUnavailable("database is not reachable") from exc
    except asyncpg.PostgresError as exc:
        sqlstate_class = (exc.sqlstate or "")[:_SQLSTATE_CLASS_LENGTH]
        if sqlstate_class in _RETRYABLE_CLASSES:
            raise StoreUnavailable("database failed transiently") from exc
        if exc.sqlstate in _RACE_SQLSTATES and exc.table_name in _TRACKING_TABLES:
            raise StoreConflict(exc.sqlstate or sqlstate_class) from exc
        if sqlstate_class in _PERSISTENT_CLASSES:
            raise StoreRejected(exc.sqlstate or sqlstate_class) from exc
        raise
