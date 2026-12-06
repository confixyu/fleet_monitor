from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from fleet.fleet_api.interfaces.http.dependencies import Deps, authenticate_operator
from fleet.fleet_api.interfaces.http.schemas import (
    StoppedVehicleOut,
    VehicleOut,
    stopped_vehicle_out,
    vehicle_out,
)

# Bounds of the filters (api.md section 3): out of range is a 422 before any query.
MIN_STOPPED_MINUTES = 1
MAX_STOPPED_MINUTES = 1440  # one day
PLATE_PATTERN = r"^[A-Z0-9-]{3,10}$"

router = APIRouter(dependencies=[Depends(authenticate_operator)])


@router.get("/v1/vehicles")
async def list_vehicles(
    deps: Deps, plate: Annotated[str | None, Query(pattern=PLATE_PATTERN)] = None
) -> list[VehicleOut]:
    return [vehicle_out(v) for v in await deps.list_vehicles.execute(plate)]


@router.get("/v1/vehicles/stopped")
async def list_stopped_vehicles(
    deps: Deps,
    min_minutes: Annotated[int, Query(ge=MIN_STOPPED_MINUTES, le=MAX_STOPPED_MINUTES)],
    zone_type: Literal["critical", "restricted", "depot"] | None = None,
) -> list[StoppedVehicleOut]:
    stopped = await deps.list_stopped_vehicles.execute(min_minutes, zone_type)
    return [stopped_vehicle_out(v) for v in stopped]
