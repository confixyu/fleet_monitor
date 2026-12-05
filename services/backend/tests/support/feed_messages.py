"""Builds `vehicle-state-changed.v1` and `alert.v1` messages as the processor publishes them."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
ZONE_ID = uuid.UUID(int=900)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def state_message(
    vehicle: int, seconds: int = 0, event: int | None = None, **overrides: Any
) -> bytes:
    """State of `vehicle` seen `seconds` after T0. `event` fixes the `event_id` (duplicates)."""
    message: dict[str, Any] = {
        "event_id": str(uuid.UUID(int=event) if event is not None else uuid.uuid4()),
        "schema_version": 1,
        "vehicle_id": str(uuid.UUID(int=vehicle)),
        "plate": f"ABC{vehicle:03d}",
        "status": "stopped",
        "previous_status": "moving",
        "position": {"lat": 4.6533, "lon": -74.0836},
        "speed_kmh": 0.4,
        "last_seen_at": _iso(T0 + timedelta(seconds=seconds)),
        "stopped_since": _iso(T0),
        "zone": {"id": str(ZONE_ID), "name": "North Port", "zone_type": "critical"},
        "occurred_at": _iso(T0 + timedelta(seconds=seconds + 1)),
    }
    message.update(overrides)
    return json.dumps(message).encode()


def alert_message(vehicle: int, alert: int | None = None, **overrides: Any) -> bytes:
    message: dict[str, Any] = {
        "alert_id": str(uuid.UUID(int=10_000 + (alert if alert is not None else vehicle))),
        "schema_version": 1,
        "alert_type": "PROLONGED_STOP_IN_CRITICAL_ZONE",
        "severity": "critical",
        "vehicle_id": str(uuid.UUID(int=vehicle)),
        "plate": f"ABC{vehicle:03d}",
        "zone": {"id": str(ZONE_ID), "name": "North Port", "zone_type": "critical"},
        "stop_id": str(uuid.UUID(int=20_000 + vehicle)),
        "stop_started_at": _iso(T0),
        "triggered_at": _iso(T0 + timedelta(minutes=20)),
        "message": f"Vehicle ABC{vehicle:03d} has been stopped for 20 minutes",
    }
    message.update(overrides)
    return json.dumps(message).encode()
