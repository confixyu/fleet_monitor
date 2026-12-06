"""Use case: the vehicles stopped for at least a number of minutes."""

from collections.abc import Sequence
from datetime import timedelta

from fleet.fleet_api.application.ports import FleetReadRepository
from fleet.fleet_api.domain.values import StoppedVehicleView
from fleet.shared.clock import Clock

SECONDS_PER_MINUTE = 60


class ListStoppedVehicles:
    def __init__(self, reader: FleetReadRepository, clock: Clock) -> None:
        self._reader = reader
        self._clock = clock

    async def execute(
        self, min_minutes: int, zone_type: str | None = None
    ) -> Sequence[StoppedVehicleView]:
        now = self._clock.now()
        vehicles = await self._reader.list_stopped(now - timedelta(minutes=min_minutes), zone_type)
        return [
            StoppedVehicleView(
                vehicle_id=v.vehicle_id,
                plate=v.plate,
                stopped_since=v.stopped_since,
                stopped_for_minutes=int(
                    (now - v.stopped_since).total_seconds() // SECONDS_PER_MINUTE
                ),
                zone=v.zone,
            )
            for v in vehicles
            if v.stopped_since is not None
        ]
