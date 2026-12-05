"""The mapper's output validates against contracts/telemetry-point.v1.schema.json."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest

from fleet.ingestion.domain.points import AcceptedTelemetryPoint, TelemetryPoint
from fleet.ingestion.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from fleet.ingestion.infrastructure.telemetry_point_mapper import TelemetryPointMapper

CONTRACTS = Path(__file__).resolve().parents[4] / "contracts"
SCHEMA = json.loads((CONTRACTS / "telemetry-point.v1.schema.json").read_text())
VEHICLE = VehicleId(uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f"))
DEVICE = DeviceId(uuid.UUID("7a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"))
RECEIVED_AT = datetime(2026, 12, 5, 15, 4, 10, 410000, tzinfo=UTC)


def _accepted(**point_overrides: object) -> AcceptedTelemetryPoint:
    fields: dict[str, object] = {
        "event_id": uuid.UUID("0193a6c2-6f00-7a01-8b2c-3d4e5f607182"),
        "recorded_at": EventTime(datetime(2026, 12, 5, 15, 4, 5, 120000, tzinfo=UTC)),
        "position": GeoPoint(4.6533, -74.0836),
        "accuracy_m": 8.5,
        "speed_kmh": 0.4,
        "heading_deg": 182.0,
        "battery_pct": 76,
    }
    fields.update(point_overrides)
    return AcceptedTelemetryPoint(
        point=TelemetryPoint(**fields),  # type: ignore[arg-type]
        vehicle_id=VEHICLE,
        device_id=DEVICE,
        batch_id=uuid.UUID("0193a6c2-7b1e-7c3a-9f10-2b4c6d8e0a11"),
        received_at=ReceivedTime(RECEIVED_AT),
    )


def _validate(value: bytes) -> dict[str, object]:
    message = json.loads(value)
    jsonschema.validate(message, SCHEMA, format_checker=jsonschema.FormatChecker())
    return message  # type: ignore[no-any-return]


@pytest.mark.unit
def test_full_point_matches_the_contract_example() -> None:
    message = TelemetryPointMapper().to_message(_accepted())

    expected = json.loads((CONTRACTS / "examples" / "telemetry-point.v1.json").read_text())
    assert _validate(message.value) == expected


@pytest.mark.unit
def test_key_is_the_vehicle_id() -> None:
    message = TelemetryPointMapper().to_message(_accepted())

    assert message.key == str(VEHICLE.value).encode()


@pytest.mark.unit
def test_point_without_optional_fields_is_valid() -> None:
    accepted = _accepted(accuracy_m=None, speed_kmh=None, heading_deg=None, battery_pct=None)

    message = _validate(TelemetryPointMapper().to_message(accepted).value)

    assert message["schema_version"] == 1
    assert "accuracy_m" not in message["position"]  # type: ignore[operator]


@pytest.mark.unit
def test_timestamps_are_utc_with_z_suffix() -> None:
    message = _validate(TelemetryPointMapper().to_message(_accepted()).value)

    assert str(message["recorded_at"]).endswith("Z")
    assert message["received_at"] == "2026-12-05T15:04:10.410Z"
