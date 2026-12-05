"""Deserializer of `telemetry-point.v1`: accepts the contract, rejects everything else."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fleet.processor.interfaces.kafka.deserializer import ContractViolation, deserialize_point

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[5] / "contracts/examples/telemetry-point.v1.json").read_text()
)

pytestmark = pytest.mark.unit


def _encode(message: dict[str, Any]) -> bytes:
    return json.dumps(message).encode()


def test_valid_message_becomes_a_telemetry_point() -> None:
    point = deserialize_point(_encode(EXAMPLE))

    assert point.event_id == uuid.UUID(EXAMPLE["event_id"])
    assert point.vehicle_id.value == uuid.UUID(EXAMPLE["vehicle_id"])
    assert point.device_id.value == uuid.UUID(EXAMPLE["device_id"])
    assert point.recorded_at.value == datetime(2026, 12, 5, 15, 4, 5, 120000, tzinfo=UTC)
    assert point.received_at.value == datetime(2026, 12, 5, 15, 4, 10, 410000, tzinfo=UTC)
    assert (point.position.lat, point.position.lon) == (4.6533, -74.0836)
    assert point.accuracy_m == EXAMPLE["position"]["accuracy_m"]
    assert point.battery_pct == EXAMPLE["battery_pct"]


def test_optional_fields_may_be_absent_or_null() -> None:
    message = {k: v for k, v in EXAMPLE.items() if k not in ("speed_kmh", "battery_pct")}
    message["heading_deg"] = None
    message["position"] = {"lat": 4.6, "lon": -74.0}

    point = deserialize_point(_encode(message))

    assert point.speed_kmh is None
    assert point.heading_deg is None
    assert point.battery_pct is None
    assert point.accuracy_m is None


def test_message_without_vehicle_id_is_rejected_with_its_reason() -> None:
    message = {k: v for k, v in EXAMPLE.items() if k != "vehicle_id"}

    with pytest.raises(ContractViolation) as error:
        deserialize_point(_encode(message))

    assert "vehicle_id" in error.value.reason
    assert "missing" in error.value.reason


def test_message_with_an_extra_field_is_rejected() -> None:
    with pytest.raises(ContractViolation) as error:
        deserialize_point(_encode({**EXAMPLE, "unexpected": 1}))

    assert "extra_forbidden" in error.value.reason


@pytest.mark.parametrize("nested", [False, True])
def test_the_name_of_an_extra_field_is_replaced_by_a_fixed_marker_in_the_reason(
    nested: bool,
) -> None:
    """m22: the producer controls the names; they must not reach the log or the DLQ header."""
    canary = "LEAK-CANARY-FIELD"
    message = (
        {**EXAMPLE, "position": {**EXAMPLE["position"], canary: 1}}
        if nested
        else {**EXAMPLE, canary: 1}
    )

    with pytest.raises(ContractViolation) as error:
        deserialize_point(_encode(message))

    assert canary not in error.value.reason
    assert "<extra-field>:extra_forbidden" in error.value.reason
    if nested:
        assert "position.<extra-field>:extra_forbidden" in error.value.reason


@pytest.mark.parametrize(
    "broken",
    [
        {"schema_version": 2},
        {"recorded_at": "2026-12-05T15:04:05"},  # no timezone
        {"position": {"lat": 91.0, "lon": 0.0}},
        {"position": {"lat": 4.6, "lon": -74.0, "extra": 1}},
        {"speed_kmh": -1},
        {"heading_deg": 360},
        {"battery_pct": 101},
        {"vehicle_id": "not-a-uuid"},
    ],
)
def test_message_that_breaks_the_contract_is_rejected(broken: dict[str, Any]) -> None:
    with pytest.raises(ContractViolation):
        deserialize_point(_encode({**EXAMPLE, **broken}))


@pytest.mark.parametrize("raw", [b"", b"not json", b"\xff\xfe", b"[]", b"null"])
def test_garbage_is_rejected(raw: bytes) -> None:
    with pytest.raises(ContractViolation):
        deserialize_point(raw)


def test_tombstone_is_rejected() -> None:
    with pytest.raises(ContractViolation):
        deserialize_point(None)


def test_reason_never_echoes_message_content() -> None:
    marker = "LEAK-CANARY-123"
    with pytest.raises(ContractViolation) as error:
        deserialize_point(
            _encode({**EXAMPLE, "vehicle_id": marker, "position": {"lat": 4.6, "lon": -74.0}})
        )

    assert marker not in error.value.reason
    assert "-74.0" not in error.value.reason
