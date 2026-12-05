"""Ports of the processor use cases (defined by the consumer, small by design)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from types import TracebackType
from typing import Protocol, Self

from fleet.processor.domain.events import DomainEvent
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import GeoPoint, ReceivedTime, VehicleId, ZoneRef


class TelemetryHistory(Protocol):
    async def append_many(self, points: Sequence[TelemetryPoint]) -> int:
        """Persist the points once each and return how many were new.

        A point with the same `vehicle_id` and `recorded_at` as a stored one is ignored.
        Raises `StoreUnavailable` when the store cannot be reached.
        """
        ...


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A message the processor cannot use, kept byte for byte with where it came from.

    `reason` never contains the content of the message (it may carry coordinates).
    """

    value: bytes | None
    stage: str
    reason: str
    partition: int
    offset: int


class DeadLetterQueue(Protocol):
    async def send(self, letter: DeadLetter) -> None:
        """Store the message and return once the broker confirmed it.

        Raises `DeadLetterUnavailable` when it did not.
        """
        ...


class VehicleTrackingRepository(Protocol):
    """One repository per aggregate: state, stops and alerts of a vehicle travel together."""

    async def get_many(self, vehicle_ids: Sequence[VehicleId]) -> dict[VehicleId, VehicleTracking]:
        """Load and lock the aggregates of the given vehicles for the open transaction.

        A vehicle without stored state comes back as an initial aggregate (two transactions
        cannot create the first state of the same vehicle at once). Vehicles unknown to the fleet
        are left out. Raises `StoreRejected` when a stored state breaks the aggregate invariants.
        """
        ...

    async def save_many(
        self, trackings: Sequence[VehicleTracking], events: Sequence[DomainEvent]
    ) -> None:
        """Persist the aggregates and the stop and alert records their events describe.

        The state only advances: when the store holds a newer one than an aggregate being saved,
        it raises and the transaction must roll back.
        """
        ...

    async def find_sweep_candidates(
        self, now: ReceivedTime, offline_after: timedelta
    ) -> list[VehicleTracking]:
        """Lock a bounded batch of the vehicles the sweeper may have to act on.

        A neutral superset: vehicles that are not offline and are silent for longer than
        `offline_after` or have an open stop, oldest reception first, skipping rows held by
        others. It encodes no alert rule: `VehicleTracking.sweep` takes every decision. A vehicle
        whose stored state is invalid is left out (and logged) instead of failing the cycle.
        Returns nothing when another instance is already sweeping.
        """
        ...


class ZoneLocator(Protocol):
    async def locate_many(self, positions: Sequence[GeoPoint]) -> list[Sequence[ZoneRef]]:
        """Zones covering each position, in the order of `positions` (empty when none)."""
        ...


class DomainEventOutbox(Protocol):
    async def add_many(self, events: Sequence[DomainEvent]) -> None:
        """Register the events that have a published contract, once each, in the open transaction.

        A repeated event (same identifier) is ignored; events that are internal are skipped.
        """
        ...


class UnitOfWork(Protocol):
    """One database transaction: state and outbox are written together or not at all."""

    @property
    def trackings(self) -> VehicleTrackingRepository: ...

    @property
    def outbox(self) -> DomainEventOutbox: ...

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Roll back anything not committed."""
        ...

    async def commit(self) -> None: ...


class Clock(Protocol):
    def now(self) -> ReceivedTime:
        """The current server time (the same clock that stamps the receptions)."""
        ...
