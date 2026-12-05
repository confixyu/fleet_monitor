"""Use case: the open alerts, most recent first."""

from collections.abc import Sequence

from fleet.fleet_api.application.ports import FleetReadRepository
from fleet.fleet_api.domain.values import AlertView


class ListOpenAlerts:
    def __init__(self, reader: FleetReadRepository) -> None:
        self._reader = reader

    async def execute(self, limit: int) -> Sequence[AlertView]:
        return await self._reader.list_open_alerts(limit)
