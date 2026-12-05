"""In-memory tracking store, unit of work and zone locator for tests.

The unit of work behaves like a transaction: reads hand out copies, writes are staged and only
`commit()` makes them visible; leaving without committing discards them.
"""

import copy
import uuid
from collections.abc import Callable, Sequence
from datetime import timedelta
from types import TracebackType
from typing import Self

from fleet.processor.application.ports import TelemetryHistory
from fleet.processor.application.use_cases.process_telemetry_batch import ProcessTelemetryBatch
from fleet.processor.application.use_cases.sweep_vehicle_states import SweepVehicleStates
from fleet.processor.domain.events import AlertRaised, DomainEvent, VehicleStateChanged
from fleet.processor.domain.tracking import VehicleTracking
from fleet.processor.domain.values import (
    GeoPoint,
    Plate,
    ReceivedTime,
    VehicleId,
    VehicleStatus,
    ZoneRef,
)
from fleet.processor.infrastructure.server_clock import ServerClock, WallClock
from tests.support.tracking import CONFIG, POLICIES


class InMemoryTrackingStore:
    """The committed data: aggregates by vehicle and the outbox (one entry per event id)."""

    def __init__(self, plates: dict[VehicleId, Plate]) -> None:
        self.plates = plates
        self.committed: dict[VehicleId, VehicleTracking] = {}
        self.outbox: list[DomainEvent] = []
        self.transactions = 0
        self._failing_commits = 0

    def fail_commits(self, times: int) -> None:
        self._failing_commits = times

    def consume_commit_failure(self) -> bool:
        if self._failing_commits > 0:
            self._failing_commits -= 1
            return True
        return False


def _outbox_key(event: DomainEvent) -> uuid.UUID | None:
    if isinstance(event, VehicleStateChanged):
        return event.event_id.value
    if isinstance(event, AlertRaised):
        return event.alert_id.value
    return None  # stop events are internal: they have no published contract


class _Repository:
    def __init__(self, store: InMemoryTrackingStore, staged: dict[VehicleId, VehicleTracking]):
        self._store = store
        self._staged = staged

    async def get_many(self, vehicle_ids: Sequence[VehicleId]) -> dict[VehicleId, VehicleTracking]:
        loaded: dict[VehicleId, VehicleTracking] = {}
        for vehicle_id in sorted(vehicle_ids, key=lambda v: v.value):
            if vehicle_id in self._store.committed:
                loaded[vehicle_id] = copy.deepcopy(self._store.committed[vehicle_id])
            elif vehicle_id in self._store.plates:
                loaded[vehicle_id] = VehicleTracking.initial(
                    vehicle_id, self._store.plates[vehicle_id]
                )
        return loaded

    async def save_many(
        self, trackings: Sequence[VehicleTracking], events: Sequence[DomainEvent]
    ) -> None:
        for tracking in trackings:
            self._staged[tracking.vehicle_id] = copy.deepcopy(tracking)

    async def find_sweep_candidates(
        self, now: ReceivedTime, offline_after: timedelta
    ) -> list[VehicleTracking]:
        """A superset on purpose: every vehicle that is not offline. The aggregate decides."""
        found = [
            copy.deepcopy(tracking)
            for tracking in self._store.committed.values()
            if tracking.status not in (None, VehicleStatus.OFFLINE)
        ]
        return sorted(found, key=lambda tracking: tracking.vehicle_id.value)


class _Outbox:
    def __init__(self, store: InMemoryTrackingStore, staged: list[DomainEvent]) -> None:
        self._store = store
        self._staged = staged

    async def add_many(self, events: Sequence[DomainEvent]) -> None:
        known = {_outbox_key(e) for e in [*self._store.outbox, *self._staged]}
        for event in events:
            key = _outbox_key(event)
            if key is not None and key not in known:
                known.add(key)
                self._staged.append(event)


class InMemoryUnitOfWork:
    def __init__(self, store: InMemoryTrackingStore) -> None:
        self._store = store
        self._staged_trackings: dict[VehicleId, VehicleTracking] = {}
        self._staged_events: list[DomainEvent] = []
        self.trackings = _Repository(store, self._staged_trackings)
        self.outbox = _Outbox(store, self._staged_events)

    async def __aenter__(self) -> Self:
        self._store.transactions += 1
        self._staged_trackings.clear()
        self._staged_events.clear()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._staged_trackings.clear()
        self._staged_events.clear()

    async def commit(self) -> None:
        if self._store.consume_commit_failure():
            raise RuntimeError("commit failed")
        self._store.committed.update(self._staged_trackings)
        self._store.outbox.extend(self._staged_events)
        self._staged_trackings.clear()
        self._staged_events.clear()


class InMemoryZoneLocator:
    """Answers with the zones `by_position` returns; counts the lookups (one per batch)."""

    def __init__(self, by_position: Callable[[GeoPoint], Sequence[ZoneRef]] | None = None) -> None:
        self._by_position = by_position or (lambda _position: [])
        self.calls = 0

    async def locate_many(self, positions: Sequence[GeoPoint]) -> list[Sequence[ZoneRef]]:
        self.calls += 1
        return [self._by_position(position) for position in positions]


def build_process_batch(
    history: TelemetryHistory,
    store: InMemoryTrackingStore | None = None,
    zones: InMemoryZoneLocator | None = None,
) -> ProcessTelemetryBatch:
    return ProcessTelemetryBatch(
        history=history,
        uow=InMemoryUnitOfWork(store or InMemoryTrackingStore({})),
        zone_locator=zones or InMemoryZoneLocator(),
        config=CONFIG,
        policies=POLICIES,
    )


def build_sweep(store: InMemoryTrackingStore, clock: WallClock) -> SweepVehicleStates:
    return SweepVehicleStates(
        uow=InMemoryUnitOfWork(store),
        clock=ServerClock(clock),
        config=CONFIG,
        policies=POLICIES,
    )
