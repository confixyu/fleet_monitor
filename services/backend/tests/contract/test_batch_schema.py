"""The HTTP batch model agrees with contracts/telemetry-batch.v1.schema.json and its examples."""

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from pydantic import ValidationError

from fleet.ingestion.domain.points import RejectedPoint
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.domain.values import DeviceId, VehicleId
from fleet.ingestion.interfaces.http.mappers import to_command
from fleet.ingestion.interfaces.http.schemas import BatchIn

CONTRACTS = Path(__file__).resolve().parents[4] / "contracts"
SCHEMA = json.loads((CONTRACTS / "telemetry-batch.v1.schema.json").read_text())
POLICY = PointValidationPolicy(future_tolerance=timedelta(minutes=5), max_age=timedelta(hours=24))
VEHICLE = VehicleId(uuid.UUID(int=1))
DEVICE = DeviceId(uuid.UUID(int=2))
EXAMPLE_TIME = datetime(2026, 12, 5, 15, 4, 10, tzinfo=UTC)


def _example(name: str) -> dict[str, Any]:
    return json.loads((CONTRACTS / "examples" / name).read_text())  # type: ignore[no-any-return]


def _schema_accepts(document: dict[str, Any]) -> bool:
    return jsonschema.Draft7Validator(SCHEMA, format_checker=jsonschema.FormatChecker()).is_valid(
        document
    )


def _model_accepts(document: dict[str, Any]) -> bool:
    # The route parses the raw bytes (JSON mode), so the contract is checked the same way:
    # strict mode only lets UUIDs and ISO dates through as text when they come from JSON.
    try:
        BatchIn.model_validate_json(json.dumps(document))
    except ValidationError:
        return False
    return True


@pytest.mark.unit
def test_valid_example_is_accepted_and_every_point_passes_the_policy() -> None:
    document = _example("telemetry-batch.v1.json")

    batch = BatchIn.model_validate_json(json.dumps(document))

    command = to_command(batch, VEHICLE, DEVICE)
    assert all(
        not isinstance(POLICY.validate(p, EXAMPLE_TIME), RejectedPoint) for p in command.points
    )


@pytest.mark.unit
def test_example_with_vehicle_id_is_rejected() -> None:
    document = _example("invalid-telemetry-batch.v1.with-vehicle-id.json")

    assert not _schema_accepts(document)
    assert not _model_accepts(document)


@pytest.mark.unit
def test_example_with_out_of_range_latitude_is_rejected_by_the_policy() -> None:
    # Ranges are judged per point by the domain (partial acceptance), not by the HTTP model,
    # so the batch parses and the point comes back as `out_of_range`.
    document = _example("invalid-telemetry-batch.v1.lat-out-of-range.json")

    assert not _schema_accepts(document)
    command = to_command(BatchIn.model_validate_json(json.dumps(document)), VEHICLE, DEVICE)
    outcomes = [POLICY.validate(p, EXAMPLE_TIME) for p in command.points]
    assert all(isinstance(o, RejectedPoint) for o in outcomes)


def _mutations() -> list[tuple[str, dict[str, Any]]]:
    base = _example("telemetry-batch.v1.json")
    point = base["points"][0]

    def with_(**changes: Any) -> dict[str, Any]:
        document = copy.deepcopy(base)
        document.update(changes)
        return document

    without_batch_id = copy.deepcopy(base)
    del without_batch_id["batch_id"]
    extra_point_field = copy.deepcopy(base)
    extra_point_field["points"][0]["vehicle_id"] = "x"
    missing_lat = copy.deepcopy(base)
    del missing_lat["points"][0]["lat"]

    def point_with(**changes: Any) -> dict[str, Any]:
        document = copy.deepcopy(base)
        document["points"][0].update(changes)
        return document

    return [
        ("no-points", with_(points=[])),
        ("one-point-over-max", with_(points=[point] * 501)),
        ("max-points", with_(points=[point] * 500)),
        ("missing-batch-id", without_batch_id),
        ("bad-batch-id", with_(batch_id="nope")),
        ("extra-batch-field", with_(extra=1)),
        ("extra-point-field", extra_point_field),
        ("missing-lat", missing_lat),
        ("lat-as-text", point_with(lat="4.6")),
        ("lon-as-text", point_with(lon="-74.08")),
        ("battery-as-text", point_with(battery_pct="50")),
        ("recorded-at-numeric", point_with(recorded_at=1_765_000_000)),
        ("lat-as-boolean", point_with(lat=True)),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "document"), _mutations(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_structure_rules_match_the_json_schema(name: str, document: dict[str, Any]) -> None:
    assert _model_accepts(document) == _schema_accepts(document), name


@pytest.mark.unit
def test_uuids_and_iso_dates_sent_as_json_text_are_still_accepted() -> None:
    document = _example("telemetry-batch.v1.json")

    batch = BatchIn.model_validate_json(json.dumps(document))

    assert isinstance(batch.batch_id, uuid.UUID)
    assert batch.points[0].recorded_at.tzinfo is not None
    assert _schema_accepts(document)
