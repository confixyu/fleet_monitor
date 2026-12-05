"""The shape of `VehicleView` and `AlertView` is fixed: the dashboard types are written by hand.

Also: the messages of `contracts/examples` (what the processor publishes) are readable by the
feed consumer, so the two sides cannot drift apart unnoticed.
"""

from pathlib import Path

import pytest

from fleet.fleet_api.interfaces.http.schemas import (
    AlertOut,
    SnapshotOut,
    VehicleOut,
    VehiclesUpdatedOut,
    alert_out,
    vehicle_out,
)
from fleet.fleet_api.interfaces.kafka.feed_messages import parse_alert, parse_state_changed

pytestmark = pytest.mark.unit

EXAMPLES = Path(__file__).resolve().parents[4] / "contracts" / "examples"

VEHICLE_VIEW = {
    "vehicle_id": "string:uuid",
    "plate": "string",
    "status": "string",
    "lat": "number",
    "lon": "number",
    "speed_kmh": "number|null",
    "last_seen_at": "string:date-time",
    "stopped_since": "string:date-time|null",
    "zone": "ZoneOut|null",
}
ALERT_VIEW = {
    "id": "string:uuid",
    "alert_type": "string",
    "severity": "string",
    "vehicle_id": "string:uuid",
    "plate": "string",
    "zone": "ZoneOut|null",
    "triggered_at": "string:date-time",
    "message": "string",
}


def _describe(schema: dict[str, object]) -> dict[str, str]:
    """A compact, comparable description of each property of a Pydantic JSON schema."""
    described = {}
    properties: dict[str, dict[str, object]] = schema["properties"]  # type: ignore[assignment]
    for name, prop in properties.items():
        options = prop.get("anyOf", [prop])
        parts = []
        for option in options:  # type: ignore[attr-defined]
            if "$ref" in option:
                parts.append(str(option["$ref"]).rsplit("/", 1)[-1])
            elif option.get("type") == "null":
                parts.append("null")
            elif option.get("type") == "string" and "format" in option:
                parts.append(f"string:{option['format']}")
            else:
                parts.append(str(option.get("type")))
        described[name] = "|".join(sorted(parts, key=lambda p: p == "null"))
    return described


def test_vehicle_view_has_the_documented_fields_and_types() -> None:
    assert _describe(VehicleOut.model_json_schema()) == {
        **VEHICLE_VIEW,
        "zone": "ZoneOut|null",
    }


def test_alert_view_has_the_documented_fields_and_types() -> None:
    assert _describe(AlertOut.model_json_schema()) == ALERT_VIEW


def test_the_sse_payloads_reuse_the_same_views() -> None:
    snapshot = SnapshotOut.model_json_schema()
    updated = VehiclesUpdatedOut.model_json_schema()

    assert set(snapshot["properties"]) == {"vehicles", "open_alerts"}
    assert set(updated["properties"]) == {"vehicles"}
    assert set(snapshot["$defs"]["VehicleOut"]["properties"]) == set(VEHICLE_VIEW)
    assert set(snapshot["$defs"]["AlertOut"]["properties"]) == set(ALERT_VIEW)


def test_the_published_state_changed_example_becomes_a_vehicle_view() -> None:
    event_id, view = parse_state_changed((EXAMPLES / "vehicle-state-changed.v1.json").read_bytes())

    out = vehicle_out(view).model_dump(mode="json")
    assert str(event_id) == "0193a6c2-8000-7b00-9c00-111122223333"
    assert out["plate"] == "ABC123"
    assert out["status"] == "stopped"
    assert out["lat"] == 4.6533
    assert out["zone"]["zone_type"] == "critical"
    assert out["last_seen_at"].endswith("Z")


def test_the_published_alert_example_becomes_an_alert_view() -> None:
    alert_id, view = parse_alert((EXAMPLES / "alert.v1.json").read_bytes())

    out = alert_out(view).model_dump(mode="json")
    assert str(alert_id) == out["id"] == "0193a6c2-9000-7c00-8d00-444455556666"
    assert out["severity"] == "critical"
    assert out["zone"]["name"] == "Puerto Norte"
