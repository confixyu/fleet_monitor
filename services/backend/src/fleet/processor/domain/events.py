"""Domain events of Fleet Tracking.

They know nothing of the Kafka contracts: `infrastructure` maps them to messages.
"""

from dataclasses import dataclass

from fleet.processor.domain.values import (
    AlertId,
    AlertSeverity,
    AlertType,
    EventTime,
    GeoPoint,
    Plate,
    ReceivedTime,
    StateEventId,
    StopId,
    VehicleId,
    VehicleStatus,
    ZoneRef,
)


@dataclass(frozen=True, slots=True)
class VehicleStateChanged:
    """The current state of a vehicle changed (position, status or zone)."""

    event_id: StateEventId
    vehicle_id: VehicleId
    plate: Plate
    status: VehicleStatus
    previous_status: VehicleStatus | None
    position: GeoPoint
    speed_kmh: float | None
    last_seen_at: EventTime
    stopped_since: EventTime | None
    zone: ZoneRef | None
    occurred_at: ReceivedTime

    @property
    def is_status_change(self) -> bool:
        """The status differs from the previous one (a moved position alone is not a change)."""
        return self.status is not self.previous_status


@dataclass(frozen=True, slots=True)
class StopStarted:
    vehicle_id: VehicleId
    stop_id: StopId
    anchor: GeoPoint
    started_at: EventTime
    zone: ZoneRef | None


@dataclass(frozen=True, slots=True)
class StopEnded:
    vehicle_id: VehicleId
    stop_id: StopId
    started_at: EventTime
    ended_at: EventTime


@dataclass(frozen=True, slots=True)
class AlertRaised:
    """An alert policy fired for a stop. One type of event for every `AlertType` (OCP)."""

    alert_id: AlertId
    alert_type: AlertType
    severity: AlertSeverity
    vehicle_id: VehicleId
    plate: Plate
    zone: ZoneRef
    stop_id: StopId
    stop_started_at: EventTime
    triggered_at: EventTime


DomainEvent = VehicleStateChanged | StopStarted | StopEnded | AlertRaised
