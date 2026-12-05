"""Maps an accepted domain point to the `telemetry-point.v1` message (ADR-012)."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fleet.ingestion.domain.points import AcceptedTelemetryPoint

SCHEMA_VERSION = 1
MICROS_PER_MILLI = 1000


@dataclass(frozen=True, slots=True)
class TelemetryMessage:
    """Key and value ready for the event bus. The key is the `vehicle_id` (per-vehicle order)."""

    key: bytes
    value: bytes


def _utc_iso(moment: datetime) -> str:
    utc = moment.astimezone(UTC)
    # Milliseconds when that is lossless (the device format); microseconds otherwise.
    precision = "milliseconds" if utc.microsecond % MICROS_PER_MILLI == 0 else "microseconds"
    return utc.isoformat(timespec=precision).replace("+00:00", "Z")


class TelemetryPointMapper:
    def to_message(self, accepted: AcceptedTelemetryPoint) -> TelemetryMessage:
        point = accepted.point
        position: dict[str, Any] = {"lat": point.position.lat, "lon": point.position.lon}
        if point.accuracy_m is not None:
            position["accuracy_m"] = point.accuracy_m
        payload = {
            "event_id": str(point.event_id),
            "schema_version": SCHEMA_VERSION,
            "vehicle_id": str(accepted.vehicle_id.value),
            "device_id": str(accepted.device_id.value),
            "batch_id": str(accepted.batch_id),
            "recorded_at": _utc_iso(point.recorded_at.value),
            "received_at": _utc_iso(accepted.received_at.value),
            "position": position,
            "speed_kmh": point.speed_kmh,
            "heading_deg": point.heading_deg,
            "battery_pct": point.battery_pct,
        }
        return TelemetryMessage(
            key=str(accepted.vehicle_id.value).encode(),
            value=json.dumps(payload, separators=(",", ":")).encode(),
        )
