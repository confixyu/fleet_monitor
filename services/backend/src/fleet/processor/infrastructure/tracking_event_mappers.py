"""Maps domain events to the `vehicle-state-changed.v1` and `alert.v1` messages (ADR-012).

The domain knows nothing of the contracts. Stop events have no published contract: they are
internal and map to nothing.
"""

import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fleet.processor.domain.events import AlertRaised, DomainEvent, VehicleStateChanged
from fleet.processor.domain.values import ZoneRef

SCHEMA_VERSION = 1
ALERT_MESSAGE_MAX_LENGTH = 300  # `message.maxLength` of alert.v1
ZONE_NAME_MAX_LENGTH = 120  # `zone.name.maxLength` of both contracts
SECONDS_PER_MINUTE = 60


@dataclass(frozen=True, slots=True)
class OutboxRecord:
    """A message ready for the outbox. `event_id` is the deduplication key of the table and
    `partition_key` the Kafka key (the vehicle, so per-vehicle order holds)."""

    event_id: uuid.UUID
    topic: str
    partition_key: uuid.UUID
    payload: dict[str, Any]


def _iso(moment: datetime) -> str:
    return moment.isoformat()  # event times are UTC-aware value objects


def _printable(text: str) -> str:
    """Drop the control, format (zero-width, bidi override), surrogate and unassigned characters.

    The plate and the zone name travel in messages that people, the dashboard and the agent read:
    a newline or a direction override there would be a way to inject text.
    """
    return "".join(char for char in text if not unicodedata.category(char).startswith("C"))


def _zone(zone: ZoneRef | None) -> dict[str, str] | None:
    if zone is None:
        return None
    name = _printable(zone.name)[:ZONE_NAME_MAX_LENGTH]
    return {"id": str(zone.id.value), "name": name, "zone_type": zone.type.value}


class TrackingEventMapper:
    def __init__(self, state_topic: str, alert_topic: str) -> None:
        self._state_topic = state_topic
        self._alert_topic = alert_topic

    def to_record(self, event: DomainEvent) -> OutboxRecord | None:
        """The record to publish for `event`, or `None` when it is internal."""
        if isinstance(event, VehicleStateChanged):
            return self._state_changed(event)
        if isinstance(event, AlertRaised):
            return self._alert(event)
        return None

    def _state_changed(self, event: VehicleStateChanged) -> OutboxRecord:
        previous = event.previous_status
        stopped_since = event.stopped_since
        payload = {
            "event_id": str(event.event_id.value),
            "schema_version": SCHEMA_VERSION,
            "vehicle_id": str(event.vehicle_id.value),
            "plate": _printable(event.plate.value),
            "status": event.status.value,
            "previous_status": previous.value if previous else None,
            "position": {"lat": event.position.lat, "lon": event.position.lon},
            "speed_kmh": event.speed_kmh,
            "last_seen_at": _iso(event.last_seen_at.value),
            "stopped_since": _iso(stopped_since.value) if stopped_since else None,
            "zone": _zone(event.zone),
            "occurred_at": _iso(event.occurred_at.value),
        }
        return OutboxRecord(
            event.event_id.value, self._state_topic, event.vehicle_id.value, payload
        )

    def _alert(self, event: AlertRaised) -> OutboxRecord:
        payload = {
            "alert_id": str(event.alert_id.value),
            "schema_version": SCHEMA_VERSION,
            "alert_type": event.alert_type.value,
            "severity": event.severity.value,
            "vehicle_id": str(event.vehicle_id.value),
            "plate": _printable(event.plate.value),
            "zone": _zone(event.zone),
            "stop_id": str(event.stop_id.value),
            "stop_started_at": _iso(event.stop_started_at.value),
            "triggered_at": _iso(event.triggered_at.value),
            "message": _alert_message(event),
        }
        return OutboxRecord(
            event.alert_id.value, self._alert_topic, event.vehicle_id.value, payload
        )


def _alert_message(event: AlertRaised) -> str:
    """Built only from structured, server-side data (plate, zone name, duration)."""
    plate = _printable(event.plate.value)
    zone_name = _printable(event.zone.name)
    elapsed = event.triggered_at.value - event.stop_started_at.value
    minutes = int(elapsed.total_seconds() // SECONDS_PER_MINUTE)
    text = f"Vehicle {plate} has been stopped for {minutes} minutes in critical zone {zone_name}"
    return text[:ALERT_MESSAGE_MAX_LENGTH]
