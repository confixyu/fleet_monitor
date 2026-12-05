"""Counts of what a batch or a sweep produced, for logs (D5: counts, never coordinates)."""

from collections.abc import Sequence
from dataclasses import dataclass

from fleet.processor.domain.events import (
    AlertRaised,
    DomainEvent,
    StopEnded,
    StopStarted,
    VehicleStateChanged,
)


@dataclass(frozen=True, slots=True)
class EventCounts:
    state_updates: int = 0  # every `VehicleStateChanged`: a point applied or a vehicle gone offline
    state_changes: int = 0  # those where the status differs from the previous one
    stops_opened: int = 0
    stops_closed: int = 0
    alerts: int = 0

    @classmethod
    def of(cls, events: Sequence[DomainEvent]) -> "EventCounts":
        updates = [e for e in events if isinstance(e, VehicleStateChanged)]
        return cls(
            state_updates=len(updates),
            state_changes=sum(1 for e in updates if e.is_status_change),
            stops_opened=sum(1 for e in events if isinstance(e, StopStarted)),
            stops_closed=sum(1 for e in events if isinstance(e, StopEnded)),
            alerts=sum(1 for e in events if isinstance(e, AlertRaised)),
        )
