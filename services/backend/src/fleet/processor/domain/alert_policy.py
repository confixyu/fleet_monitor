"""Alert policies: when a tracked vehicle deserves an alert (RF-08).

A policy decides and builds its own event. A new alert type is a new policy, injected in
`bootstrap`: neither `VehicleTracking` nor the use cases change (OCP). The aggregate guards I3
(one alert per type and stop) and I4 (no alerts for deferred data) around the policies.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Protocol

from fleet.processor.domain.events import AlertRaised
from fleet.processor.domain.values import AlertId, AlertSeverity, AlertType, VehicleStatus, ZoneType

if TYPE_CHECKING:
    from fleet.processor.domain.tracking import VehicleTracking
    from fleet.processor.domain.values import EventTime


class AlertPolicy(Protocol):
    @property
    def alert_type(self) -> AlertType: ...

    def evaluate(self, tracking: VehicleTracking, now: EventTime) -> AlertRaised | None:
        """The alert `tracking` deserves at `now` (event time), or `None`."""
        ...


@dataclass(frozen=True, slots=True)
class ProlongedStopInCriticalZone:
    """Stopped, in a critical zone, for at least `alert_after` of event time."""

    alert_after: timedelta
    alert_type: AlertType = AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE
    severity: AlertSeverity = AlertSeverity.CRITICAL

    def evaluate(self, tracking: VehicleTracking, now: EventTime) -> AlertRaised | None:
        stop, zone = tracking.open_stop, tracking.current_zone
        if tracking.status is not VehicleStatus.STOPPED or stop is None or zone is None:
            return None
        if (
            zone.type is not ZoneType.CRITICAL
            or now.value - stop.started_at.value < self.alert_after
        ):
            return None
        return AlertRaised(
            alert_id=AlertId.derive(stop.id, self.alert_type),
            alert_type=self.alert_type,
            severity=self.severity,
            vehicle_id=tracking.vehicle_id,
            plate=tracking.plate,
            zone=zone,
            stop_id=stop.id,
            stop_started_at=stop.started_at,
            triggered_at=now,
        )
