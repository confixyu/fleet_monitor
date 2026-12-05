"""Builds `telemetry-point.v1` messages as ingestion would publish them."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

T0 = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)
BATCH_ID = uuid.UUID(int=999)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def point_message(vehicle: int, seconds: int = 0, **overrides: Any) -> bytes:
    """A valid message of vehicle `vehicle`, `seconds` after T0; `overrides` replace keys."""
    message: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "schema_version": 1,
        "vehicle_id": str(uuid.UUID(int=vehicle)),
        "device_id": str(uuid.UUID(int=1000 + vehicle)),
        "batch_id": str(BATCH_ID),
        "recorded_at": _iso(T0 + timedelta(seconds=seconds)),
        "received_at": _iso(T0 + timedelta(seconds=seconds + 2)),
        "position": {"lat": 4.6533, "lon": -74.0836, "accuracy_m": 8.5},
        "speed_kmh": 0.4,
        "heading_deg": 182.0,
        "battery_pct": 76,
    }
    message.update(overrides)
    return json.dumps(message).encode()


def message_without_vehicle_id(vehicle: int, seconds: int = 0) -> bytes:
    message = json.loads(point_message(vehicle, seconds))
    del message["vehicle_id"]
    return json.dumps(message).encode()
