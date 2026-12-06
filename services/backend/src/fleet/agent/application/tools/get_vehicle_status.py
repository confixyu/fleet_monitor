"""Tool: the current status of one vehicle, found by its exact plate."""

from collections.abc import Mapping

from fleet.agent.application.ports import FleetQueryPort
from fleet.agent.application.tools.arguments import reject_unknown, required_text
from fleet.agent.application.tools.tool import ToolResult, ToolSpec, guarded
from fleet.agent.domain import OperatorSession, Plate, ToolName, VehicleStatus

SPEC = ToolSpec(
    name=ToolName.GET_VEHICLE_STATUS,
    description=(
        "Get the current status of one vehicle by its exact plate: moving, stopped or offline, "
        "speed, when it was last seen, since when it is stopped and in which zone."
    ),
    parameters={
        "type": "object",
        "properties": {
            "plate": {
                "type": "string",
                "pattern": "^[A-Z0-9-]{3,10}$",
                "description": "Exact plate in upper case, for example SIM-0001",
            }
        },
        "required": ["plate"],
        "additionalProperties": False,
    },
)


def _summary(vehicle: VehicleStatus) -> dict[str, object]:
    zone = (
        None
        if vehicle.zone is None
        else {"name": vehicle.zone.name, "type": vehicle.zone.zone_type}
    )
    return {
        "plate": vehicle.plate,
        "status": vehicle.status,
        "speed_kmh": vehicle.speed_kmh,
        "last_seen_at": vehicle.last_seen_at.isoformat(),
        "stopped_since": None
        if vehicle.stopped_since is None
        else vehicle.stopped_since.isoformat(),
        "zone": zone,
    }


class GetVehicleStatus:
    def __init__(self, fleet: FleetQueryPort) -> None:
        self._fleet = fleet

    @property
    def spec(self) -> ToolSpec:
        return SPEC

    async def run(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        return await guarded(lambda: self._get(arguments, session))

    async def _get(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        reject_unknown(arguments, frozenset({"plate"}))
        plate = Plate(required_text(arguments, "plate"))
        vehicle = await self._fleet.find_vehicle(plate, session)
        if vehicle is None:
            return ToolResult(True, {"found": False})
        return ToolResult(True, {"found": True, "vehicle": _summary(vehicle)})
