"""The agent's tools: read-only, typed, bounded, without any LLM framework (control A1)."""

from fleet.agent.application.tools.find_stopped_vehicles import FindStoppedVehicles
from fleet.agent.application.tools.get_vehicle_status import GetVehicleStatus
from fleet.agent.application.tools.list_active_alerts import ListActiveAlerts
from fleet.agent.application.tools.tool import MAX_TOOL_RESULTS, Tool, ToolResult, ToolSpec

__all__ = [
    "MAX_TOOL_RESULTS",
    "FindStoppedVehicles",
    "GetVehicleStatus",
    "ListActiveAlerts",
    "Tool",
    "ToolResult",
    "ToolSpec",
]
