"""The tracking mappers' output validates against the v1 contracts (ADR-012)."""

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from fleet.processor.domain.events import AlertRaised, StopEnded, StopStarted, VehicleStateChanged
from fleet.processor.domain.values import (
    AlertId,
    AlertSeverity,
    AlertType,
    EventTime,
    Plate,
    ReceivedTime,
    StateEventId,
    StopId,
    VehicleStatus,
    ZoneId,
    ZoneRef,
    ZoneType,
)
from fleet.processor.infrastructure.tracking_event_mappers import (
    ALERT_MESSAGE_MAX_LENGTH,
    TrackingEventMapper,
)
from tests.support.tracking import CRITICAL, HERE, T0, vehicle_id

pytestmark = pytest.mark.unit

CONTRACTS = Path(__file__).resolve().parents[4] / "contracts"
STATE_SCHEMA = json.loads((CONTRACTS / "vehicle-state-changed.v1.schema.json").read_text())
ALERT_SCHEMA = json.loads((CONTRACTS / "alert.v1.schema.json").read_text())
STATE_TOPIC = "vehicle.state-changed.v1"
ALERT_TOPIC = "alerts.v1"
MAPPER = TrackingEventMapper(state_topic=STATE_TOPIC, alert_topic=ALERT_TOPIC)
STOP = StopId(uuid.UUID(int=7))
STOP_MINUTES = 21


def _validate(payload: dict[str, Any], schema: dict[str, Any]) -> None:
    jsonschema.validate(payload, schema, format_checker=jsonschema.FormatChecker())


def _state(**overrides: Any) -> VehicleStateChanged:
    fields: dict[str, Any] = {
        "event_id": StateEventId(uuid.UUID(int=99)),
        "vehicle_id": vehicle_id(1),
        "plate": Plate("ABC123"),
        "status": VehicleStatus.STOPPED,
        "previous_status": VehicleStatus.MOVING,
        "position": HERE,
        "speed_kmh": 0.4,
        "last_seen_at": EventTime(T0),
        "stopped_since": EventTime(T0 - timedelta(minutes=2)),
        "zone": CRITICAL,
        "occurred_at": ReceivedTime(T0 + timedelta(seconds=2)),
    }
    fields.update(overrides)
    return VehicleStateChanged(**fields)


def _alert(**overrides: Any) -> AlertRaised:
    fields: dict[str, Any] = {
        "alert_id": AlertId.derive(STOP, AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE),
        "alert_type": AlertType.PROLONGED_STOP_IN_CRITICAL_ZONE,
        "severity": AlertSeverity.CRITICAL,
        "vehicle_id": vehicle_id(1),
        "plate": Plate("ABC123"),
        "zone": CRITICAL,
        "stop_id": STOP,
        "stop_started_at": EventTime(T0),
        "triggered_at": EventTime(T0 + timedelta(minutes=STOP_MINUTES)),
    }
    fields.update(overrides)
    return AlertRaised(**fields)


def test_a_state_change_validates_and_goes_to_the_state_topic_keyed_by_vehicle() -> None:
    event = _state()

    record = MAPPER.to_record(event)

    assert record is not None
    _validate(record.payload, STATE_SCHEMA)
    assert record.topic == STATE_TOPIC
    assert record.event_id == event.event_id.value
    assert record.partition_key == event.vehicle_id.value
    assert record.payload["status"] == "stopped"
    assert record.payload["previous_status"] == "moving"
    assert record.payload["stopped_since"] == "2026-12-05T14:58:00+00:00"
    assert record.payload["zone"] == {
        "id": str(CRITICAL.id.value),
        "name": "North Port",
        "zone_type": "critical",
    }


def test_a_first_point_outside_any_zone_validates_with_nulls() -> None:
    event = _state(
        status=VehicleStatus.MOVING,
        previous_status=None,
        speed_kmh=None,
        stopped_since=None,
        zone=None,
    )

    record = MAPPER.to_record(event)

    assert record is not None
    _validate(record.payload, STATE_SCHEMA)
    assert record.payload["zone"] is None
    assert record.payload["previous_status"] is None


def test_an_offline_event_validates() -> None:
    record = MAPPER.to_record(_state(status=VehicleStatus.OFFLINE, stopped_since=None))

    assert record is not None
    _validate(record.payload, STATE_SCHEMA)
    assert record.payload["status"] == "offline"


def test_an_alert_validates_and_keeps_the_stored_alert_id() -> None:
    event = _alert()

    record = MAPPER.to_record(event)

    assert record is not None
    _validate(record.payload, ALERT_SCHEMA)
    assert record.topic == ALERT_TOPIC
    assert record.event_id == event.alert_id.value
    assert record.payload["alert_id"] == str(event.alert_id.value)
    assert record.partition_key == event.vehicle_id.value


def test_the_alert_message_names_plate_zone_and_minutes_only() -> None:
    record = MAPPER.to_record(_alert())

    assert record is not None
    message = record.payload["message"]
    assert "ABC123" in message
    assert "North Port" in message
    assert str(STOP_MINUTES) in message
    assert str(HERE.lat) not in message
    assert str(HERE.lon) not in message


def test_control_characters_of_the_plate_and_the_zone_never_reach_the_alert() -> None:
    """m23: the agent and the dashboard read these strings; a newline or a bidi override in a
    zone name or a plate would be an injection channel."""
    zone = ZoneRef(ZoneId(uuid.UUID(int=5)), "North\nPort\u202e\x00", ZoneType.CRITICAL)
    plate = Plate("AB\tC\r\n123\u200b")

    record = MAPPER.to_record(_alert(zone=zone, plate=plate))

    assert record is not None
    _validate(record.payload, ALERT_SCHEMA)
    assert record.payload["plate"] == "ABC123"
    assert record.payload["zone"]["name"] == "NorthPort"
    assert record.payload["message"] == (
        f"Vehicle ABC123 has been stopped for {STOP_MINUTES} minutes in critical zone NorthPort"
    )


def test_the_alert_message_never_exceeds_the_contract_limit() -> None:
    long_zone = ZoneRef(ZoneId(uuid.UUID(int=5)), "Z" * 1000, ZoneType.CRITICAL)

    record = MAPPER.to_record(_alert(zone=long_zone))

    assert record is not None
    assert len(record.payload["message"]) <= ALERT_MESSAGE_MAX_LENGTH == 300


@pytest.mark.parametrize(
    "event",
    [
        StopStarted(vehicle_id(1), STOP, HERE, EventTime(T0), CRITICAL),
        StopEnded(vehicle_id(1), STOP, EventTime(T0), EventTime(T0 + timedelta(minutes=5))),
    ],
    ids=["stop-started", "stop-ended"],
)
def test_internal_stop_events_have_no_published_contract(event: StopStarted | StopEnded) -> None:
    assert MAPPER.to_record(event) is None
