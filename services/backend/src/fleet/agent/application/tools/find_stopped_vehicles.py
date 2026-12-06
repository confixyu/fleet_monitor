"""Tool: vehicles stopped for at least a number of minutes, optionally in one type of zone."""

from collections.abc import Mapping

from fleet.agent.application.ports import FleetQueryPort
from fleet.agent.application.tools.arguments import (
    integer_in_range,
    optional_choice,
    reject_unknown,
)
from fleet.agent.application.tools.tool import ToolResult, ToolSpec, bounded, guarded
from fleet.agent.domain import (
    MAX_STOPPED_MINUTES,
    MIN_STOPPED_MINUTES,
    OperatorSession,
    StoppedVehicle,
    ToolName,
    ZoneType,
)

SPEC = ToolSpec(
    name=ToolName.FIND_STOPPED_VEHICLES,
    description=(
        "Find the vehicles that have been stopped for at least `min_minutes` minutes, optionally "
        "only inside zones of one type. Returns plate, minutes stopped and zone."
    ),
    parameters={
        "type": "object",
        "properties": {
            "min_minutes": {
                "type": "integer",
                "minimum": MIN_STOPPED_MINUTES,
                "maximum": MAX_STOPPED_MINUTES,
                "description": "Minimum minutes the vehicle has been stopped",
            },
            "zone_type": {
                "type": ["string", "null"],
                "enum": [*(zone.value for zone in ZoneType), None],
                "description": "Only vehicles inside a zone of this type; null for any zone",
            },
        },
        "required": ["min_minutes"],
        "additionalProperties": False,
    },
)


def _summary(vehicle: StoppedVehicle) -> dict[str, object]:
    zone = (
        None
        if vehicle.zone is None
        else {"name": vehicle.zone.name, "type": vehicle.zone.zone_type}
    )
    return {
        "plate": vehicle.plate,
        "stopped_for_minutes": vehicle.stopped_for_minutes,
        "zone": zone,
    }


class FindStoppedVehicles:
    def __init__(self, fleet: FleetQueryPort) -> None:
        self._fleet = fleet

    @property
    def spec(self) -> ToolSpec:
        return SPEC

    async def run(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        return await guarded(lambda: self._find(arguments, session))

    async def _find(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        reject_unknown(arguments, frozenset({"min_minutes", "zone_type"}))
        minutes = integer_in_range(
            arguments, "min_minutes", MIN_STOPPED_MINUTES, MAX_STOPPED_MINUTES
        )
        zone_type = optional_choice(arguments, "zone_type", ZoneType)
        found = await self._fleet.find_stopped(minutes, zone_type, session)
        vehicles, truncated = bounded(found)
        return ToolResult(
            True,
            {
                "count": len(vehicles),
                "truncated": truncated,
                "vehicles": [_summary(v) for v in vehicles],
            },
        )
