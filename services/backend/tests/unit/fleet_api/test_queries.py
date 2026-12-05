"""`ListVehicles` and `ListOpenAlerts` hand the read model through."""

import pytest

from fleet.fleet_api.application.use_cases.list_open_alerts import ListOpenAlerts
from fleet.fleet_api.application.use_cases.list_vehicles import ListVehicles
from tests.fakes.fleet_api import FakeFleetRead, alert_view, vehicle_view

pytestmark = pytest.mark.unit


async def test_list_vehicles_returns_every_vehicle() -> None:
    vehicles = [vehicle_view(1), vehicle_view(2, "stopped")]

    result = await ListVehicles(FakeFleetRead(vehicles=vehicles)).execute()

    assert list(result) == vehicles


async def test_list_open_alerts_passes_the_limit_and_returns_the_alerts() -> None:
    reader = FakeFleetRead(alerts=[alert_view(3), alert_view(2), alert_view(1)])

    result = await ListOpenAlerts(reader).execute(limit=2)

    assert [a.plate for a in result] == ["ABC003", "ABC002"]
    assert reader.requested_limits == [2]
