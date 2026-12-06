"""The three tools: strict arguments, bounded results, no call to the fleet on bad input."""

from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from fleet.agent.application.tools import (
    MAX_TOOL_RESULTS,
    FindStoppedVehicles,
    GetVehicleStatus,
    ListActiveAlerts,
    Tool,
)
from fleet.agent.domain import VehicleStatus
from tests.fakes.agent import CRITICAL_ZONE, SESSION, FakeFleetQuery, alert, stopped

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("tool_for", "arguments"),
    [
        (FindStoppedVehicles, {"min_minutes": 5000}),
        (FindStoppedVehicles, {"min_minutes": 0}),
        (FindStoppedVehicles, {"min_minutes": "20"}),
        (FindStoppedVehicles, {"min_minutes": True}),
        (FindStoppedVehicles, {}),
        (FindStoppedVehicles, {"min_minutes": 20, "zone_type": "lobby"}),
        (FindStoppedVehicles, {"min_minutes": 20, "sql": "DROP TABLE"}),
        (GetVehicleStatus, {"plate": "abc"}),
        (GetVehicleStatus, {"plate": "A"}),
        (GetVehicleStatus, {"plate": "SIM-0001\n"}),
        (GetVehicleStatus, {"plate": "'; DROP TABLE vehicles;--"}),
        (GetVehicleStatus, {"plate": 12345}),
        (GetVehicleStatus, {}),
        (ListActiveAlerts, {"severity": "fatal"}),
        (ListActiveAlerts, {"severity": 3}),
        (ListActiveAlerts, {"limit": 10}),
    ],
)
async def test_invalid_arguments_are_rejected_before_calling_the_fleet(
    tool_for: type[Tool], arguments: Mapping[str, object]
) -> None:
    fleet = FakeFleetQuery(stopped_vehicles=[stopped(1)], alerts=[alert(1)])
    tool = tool_for(fleet)  # type: ignore[call-arg]

    result = await tool.run(arguments, SESSION)

    assert result.ok is False
    assert result.payload["error"] == "invalid_arguments"
    assert fleet.calls == []


async def test_find_stopped_vehicles_passes_the_typed_arguments_and_the_session() -> None:
    fleet = FakeFleetQuery(stopped_vehicles=[stopped(1, 25)])

    result = await FindStoppedVehicles(fleet).run(
        {"min_minutes": 20, "zone_type": "critical"}, SESSION
    )

    assert fleet.calls == [("find_stopped", 20, "critical")]
    assert fleet.sessions == [SESSION]
    assert result.ok is True
    assert result.payload == {
        "count": 1,
        "truncated": False,
        "vehicles": [
            {
                "plate": "SIM-0001",
                "stopped_for_minutes": 25,
                "zone": {"name": "North Port", "type": "critical"},
            }
        ],
    }


async def test_a_null_zone_type_means_any_zone() -> None:
    fleet = FakeFleetQuery()

    result = await FindStoppedVehicles(fleet).run({"min_minutes": 20, "zone_type": None}, SESSION)

    assert result.ok is True
    assert fleet.calls == [("find_stopped", 20, None)]


async def test_stopped_vehicles_are_cut_to_fifty_and_marked_as_truncated() -> None:
    fleet = FakeFleetQuery(stopped_vehicles=[stopped(n) for n in range(MAX_TOOL_RESULTS + 30)])

    result = await FindStoppedVehicles(fleet).run({"min_minutes": 1}, SESSION)

    assert result.payload["count"] == MAX_TOOL_RESULTS == 50
    assert len(result.payload["vehicles"]) == 50
    assert result.payload["truncated"] is True


async def test_alerts_are_cut_to_fifty_and_marked_as_truncated() -> None:
    fleet = FakeFleetQuery(alerts=[alert(n) for n in range(MAX_TOOL_RESULTS + 5)])

    result = await ListActiveAlerts(fleet).run({}, SESSION)

    assert len(result.payload["alerts"]) == 50
    assert result.payload["truncated"] is True


async def test_exactly_fifty_alerts_are_not_truncated() -> None:
    fleet = FakeFleetQuery(alerts=[alert(n) for n in range(MAX_TOOL_RESULTS)])

    result = await ListActiveAlerts(fleet).run({"severity": "critical"}, SESSION)

    assert result.payload["truncated"] is False
    assert fleet.calls == [("list_alerts", "critical", MAX_TOOL_RESULTS + 1)]


async def test_a_vehicle_is_reported_by_status_without_coordinates() -> None:
    vehicle = VehicleStatus(
        "SIM-0001", "stopped", 0.0, datetime(2026, 12, 5, 15, 0, tzinfo=UTC), None, CRITICAL_ZONE
    )
    fleet = FakeFleetQuery(vehicle=vehicle)

    result = await GetVehicleStatus(fleet).run({"plate": "SIM-0001"}, SESSION)

    assert fleet.calls == [("find_vehicle", "SIM-0001")]
    assert result.payload["found"] is True
    assert not {"lat", "lon"} & set(result.payload["vehicle"])
    assert result.payload["vehicle"]["status"] == "stopped"


async def test_an_unknown_plate_is_a_normal_empty_answer() -> None:
    result = await GetVehicleStatus(FakeFleetQuery()).run({"plate": "ZZZ-999"}, SESSION)

    assert result.ok is True
    assert result.payload == {"found": False}


@pytest.mark.parametrize(
    ("tool_for", "arguments"),
    [
        (FindStoppedVehicles, {"min_minutes": 20}),
        (GetVehicleStatus, {"plate": "SIM-0001"}),
        (ListActiveAlerts, {}),
    ],
)
async def test_unavailable_fleet_data_becomes_a_result_the_model_can_explain(
    tool_for: type[Tool], arguments: Mapping[str, object]
) -> None:
    fleet = FakeFleetQuery()
    fleet.down = True

    result = await tool_for(fleet).run(arguments, SESSION)  # type: ignore[call-arg]

    assert result.ok is False
    assert result.payload["error"] == "data_unavailable"
    assert "datos no disponibles" in str(result.payload["message"])
