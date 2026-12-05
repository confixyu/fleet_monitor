"""Use case: sweep for offline vehicles and for stops no new point will alert (RF-10).

It only loads, calls `VehicleTracking.sweep`, saves and writes the outbox: what the passing of
time changes is decided by the aggregate.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from fleet.processor.application.ports import Clock, UnitOfWork
from fleet.processor.application.summaries import EventCounts
from fleet.processor.domain.alert_policy import AlertPolicy
from fleet.processor.domain.events import DomainEvent
from fleet.processor.domain.tracking import TrackingConfig, VehicleTracking


@dataclass(frozen=True, slots=True)
class SweepSummary:
    candidates: int
    events: int
    counts: EventCounts = EventCounts()


@dataclass(frozen=True, slots=True)
class SweepVehicleStates:
    uow: UnitOfWork
    clock: Clock
    config: TrackingConfig
    policies: Sequence[AlertPolicy]

    async def execute(self) -> SweepSummary:
        now = self.clock.now()
        events: list[DomainEvent] = []
        changed: list[VehicleTracking] = []
        async with self.uow:
            candidates = await self.uow.trackings.find_sweep_candidates(
                now, self.config.offline_after
            )
            for tracking in candidates:
                produced = tracking.sweep(now, self.config, self.policies)
                if produced:  # the candidates are a superset: most have nothing to save
                    changed.append(tracking)
                    events.extend(produced)
            if changed:
                await self.uow.trackings.save_many(changed, events)
                await self.uow.outbox.add_many(events)
                await self.uow.commit()
        return SweepSummary(
            candidates=len(candidates), events=len(events), counts=EventCounts.of(events)
        )
