"""Use case: persist a batch of points and apply it to the vehicle tracking (RF-04 to RF-10).

It only orchestrates; every rule lives in `VehicleTracking` and its policies.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from fleet.processor.application.ports import TelemetryHistory, UnitOfWork, ZoneLocator
from fleet.processor.application.summaries import EventCounts
from fleet.processor.domain.alert_policy import AlertPolicy
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.tracking import ApplyOutcome, TrackingConfig
from fleet.processor.domain.values import VehicleId, ZoneRef


@dataclass(frozen=True, slots=True)
class BatchSummary:
    inserted: int
    duplicates: int
    events: int = 0
    applied: int = 0  # points that moved the state (the rest were late: history only)
    late: int = 0
    counts: EventCounts = EventCounts()


@dataclass(frozen=True, slots=True)
class ProcessTelemetryBatch:
    history: TelemetryHistory
    uow: UnitOfWork
    zone_locator: ZoneLocator
    config: TrackingConfig
    policies: Sequence[AlertPolicy]

    async def execute(self, points: Sequence[TelemetryPoint]) -> BatchSummary:
        if not points:
            return BatchSummary(inserted=0, duplicates=0)
        # The history goes first and outside the state transaction: if the state fails, the
        # retry finds the points already stored and applies them to the state, which did not move.
        inserted = await self.history.append_many(points)
        outcomes = await self._track(_group_by_vehicle(points))
        events = [event for outcome in outcomes for event in outcome.events]
        applied = sum(1 for outcome in outcomes if outcome.applied)
        return BatchSummary(
            inserted=inserted,
            duplicates=len(points) - inserted,
            events=len(events),
            applied=applied,
            late=len(outcomes) - applied,
            counts=EventCounts.of(events),
        )

    async def _track(self, by_vehicle: dict[VehicleId, list[TelemetryPoint]]) -> list[ApplyOutcome]:
        """The outcome of every point that belonged to a vehicle of the fleet."""
        ordered = [point for group in by_vehicle.values() for point in group]
        # Before the transaction: the zone lookup must not hold the vehicle locks. It pairs with
        # `ordered` by index.
        zones = await self.zone_locator.locate_many([point.position for point in ordered])
        located = _group_with_zones(ordered, zones)
        outcomes: list[ApplyOutcome] = []
        async with self.uow:
            trackings = await self.uow.trackings.get_many(list(by_vehicle))
            for vehicle_id, tracking in trackings.items():  # vehicles outside the fleet are absent
                for point, found in located[vehicle_id]:
                    outcomes.append(tracking.apply(point, found, self.config, self.policies))
            events = [event for outcome in outcomes for event in outcome.events]
            await self.uow.trackings.save_many(list(trackings.values()), events)
            await self.uow.outbox.add_many(events)
            await self.uow.commit()
        return outcomes


def _group_with_zones(
    points: Sequence[TelemetryPoint], zones: Sequence[Sequence[ZoneRef]]
) -> dict[VehicleId, list[tuple[TelemetryPoint, Sequence[ZoneRef]]]]:
    """Each point with its zones (matched by position in the sequence), per vehicle."""
    located: defaultdict[VehicleId, list[tuple[TelemetryPoint, Sequence[ZoneRef]]]] = defaultdict(
        list
    )
    for point, found in zip(points, zones, strict=True):
        located[point.vehicle_id].append((point, found))
    return located


def _group_by_vehicle(points: Sequence[TelemetryPoint]) -> dict[VehicleId, list[TelemetryPoint]]:
    """Points of each vehicle in event-time order (Kafka keeps order per partition, not in time)."""
    groups: defaultdict[VehicleId, list[TelemetryPoint]] = defaultdict(list)
    for point in points:
        groups[point.vehicle_id].append(point)
    return {
        vehicle_id: sorted(group, key=lambda point: point.recorded_at.value)
        for vehicle_id, group in groups.items()
    }
