"""Tool: the open alerts, optionally of one severity."""

from collections.abc import Mapping

from fleet.agent.application.ports import FleetQueryPort
from fleet.agent.application.tools.arguments import optional_choice, reject_unknown
from fleet.agent.application.tools.tool import (
    MAX_TOOL_RESULTS,
    ToolResult,
    ToolSpec,
    bounded,
    guarded,
)
from fleet.agent.domain import ActiveAlert, OperatorSession, Severity, ToolName

SPEC = ToolSpec(
    name=ToolName.LIST_ACTIVE_ALERTS,
    description=(
        "List the open alerts, most recent first, optionally only of one severity. Returns plate, "
        "severity, alert type, when it was raised and zone."
    ),
    parameters={
        "type": "object",
        "properties": {
            "severity": {
                "type": ["string", "null"],
                "enum": [*(severity.value for severity in Severity), None],
                "description": "Only alerts of this severity; null for all",
            }
        },
        "required": [],
        "additionalProperties": False,
    },
)


def _summary(alert: ActiveAlert) -> dict[str, object]:
    zone = None if alert.zone is None else {"name": alert.zone.name, "type": alert.zone.zone_type}
    return {
        "plate": alert.plate,
        "severity": alert.severity,
        "alert_type": alert.alert_type,
        "triggered_at": alert.triggered_at.isoformat(),
        "zone": zone,
    }


class ListActiveAlerts:
    def __init__(self, fleet: FleetQueryPort) -> None:
        self._fleet = fleet

    @property
    def spec(self) -> ToolSpec:
        return SPEC

    async def run(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        return await guarded(lambda: self._list(arguments, session))

    async def _list(self, arguments: Mapping[str, object], session: OperatorSession) -> ToolResult:
        reject_unknown(arguments, frozenset({"severity"}))
        severity = optional_choice(arguments, "severity", Severity)
        # One more than the cap, to know whether something was left out.
        found = await self._fleet.list_alerts(severity, MAX_TOOL_RESULTS + 1, session)
        alerts, truncated = bounded(found)
        return ToolResult(
            True,
            {"count": len(alerts), "truncated": truncated, "alerts": [_summary(a) for a in alerts]},
        )
