"""Use case: the current state of every vehicle, or of the one with a given plate."""

from collections.abc import Sequence

from fleet.fleet_api.application.ports import FleetReadRepository
from fleet.fleet_api.domain.values import VehicleView


class ListVehicles:
    def __init__(self, reader: FleetReadRepository) -> None:
        self._reader = reader

    async def execute(self, plate: str | None = None) -> Sequence[VehicleView]:
        return await self._reader.list_vehicles(plate)
