from fastapi import APIRouter, Depends

from fleet.fleet_api.interfaces.http.dependencies import Deps, authenticate_operator
from fleet.fleet_api.interfaces.http.schemas import VehicleOut, vehicle_out

router = APIRouter(dependencies=[Depends(authenticate_operator)])


@router.get("/v1/vehicles")
async def list_vehicles(deps: Deps) -> list[VehicleOut]:
    return [vehicle_out(v) for v in await deps.list_vehicles.execute()]
