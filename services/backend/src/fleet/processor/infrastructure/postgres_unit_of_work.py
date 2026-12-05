"""One database transaction for the tracking state and its outbox (design decision 3).

An instance serves one transaction at a time: concurrent users (the consumer and the sweeper)
each get their own instance.

This is a factory per transaction: `__aenter__` creates the repository and the outbox on the
connection of that transaction, so they cannot be injected ready-made (they need the connection
that only exists once the transaction opens). That is a deliberate exception to DI3 (adapters
are built in `bootstrap`): the exception is confined to this class, which receives everything
else (pool, timeout, mapper) from `bootstrap`.
"""

import logging
from types import TracebackType
from typing import Self

import asyncpg
from asyncpg.pool import PoolConnectionProxy
from asyncpg.transaction import Transaction

from fleet.processor.infrastructure.postgres_domain_event_outbox import PostgresDomainEventOutbox
from fleet.processor.infrastructure.postgres_errors import translate_database_errors
from fleet.processor.infrastructure.postgres_vehicle_tracking_repository import (
    PostgresVehicleTrackingRepository,
)
from fleet.processor.infrastructure.tracking_event_mappers import TrackingEventMapper
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)


class _OpenTransaction:
    def __init__(
        self,
        connection: PoolConnectionProxy,
        transaction: Transaction,
        trackings: PostgresVehicleTrackingRepository,
        outbox: PostgresDomainEventOutbox,
    ) -> None:
        self.connection = connection
        self.transaction = transaction
        self.trackings = trackings
        self.outbox = outbox
        self.committed = False


class PostgresUnitOfWork:
    def __init__(self, pool: asyncpg.Pool, timeout_s: float, mapper: TrackingEventMapper) -> None:
        self._pool = pool
        self._timeout_s = timeout_s
        self._mapper = mapper
        self._open: _OpenTransaction | None = None

    @property
    def trackings(self) -> PostgresVehicleTrackingRepository:
        return self._current().trackings

    @property
    def outbox(self) -> PostgresDomainEventOutbox:
        return self._current().outbox

    async def __aenter__(self) -> Self:
        if self._open is not None:
            raise RuntimeError("this unit of work is already in use")
        with translate_database_errors():
            connection = await self._pool.acquire(timeout=self._timeout_s)
            try:
                transaction = connection.transaction()
                await transaction.start()
            except BaseException:
                await self._pool.release(connection)
                raise
        self._open = _OpenTransaction(
            connection,
            transaction,
            PostgresVehicleTrackingRepository(connection, self._timeout_s),
            PostgresDomainEventOutbox(connection, self._mapper, self._timeout_s),
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        opened, self._open = self._open, None
        if opened is None:
            return
        try:
            if not opened.committed:
                await _rollback(opened)
        finally:
            await self._pool.release(opened.connection)

    async def commit(self) -> None:
        opened = self._current()
        with translate_database_errors():
            await opened.transaction.commit()
        opened.committed = True

    def _current(self) -> _OpenTransaction:
        if self._open is None:
            raise RuntimeError("the unit of work is not open: use it with `async with`")
        return self._open


async def _rollback(opened: _OpenTransaction) -> None:
    try:
        await opened.transaction.rollback()
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError) as error:
        # The connection is unusable: the server aborts the transaction when it drops.
        log_event(
            logger,
            "rollback_failed",
            level=logging.WARNING,
            error_type=type(error).__name__,
        )
        opened.connection.terminate()
