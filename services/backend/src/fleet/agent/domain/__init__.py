"""Domain of the agent: value objects, results of the tools and typed errors."""

from fleet.agent.domain.errors import (
    AssistantUnavailable,
    DataUnavailable,
    InvalidChatMessage,
    InvalidToolArguments,
    LimitExceeded,
    QuestionLimitReached,
)
from fleet.agent.domain.results import ActiveAlert, StoppedVehicle, VehicleStatus, ZoneRef
from fleet.agent.domain.values import (
    MAX_MESSAGE_CHARS,
    MAX_STOPPED_MINUTES,
    MIN_STOPPED_MINUTES,
    ChatMessage,
    OperatorSession,
    Plate,
    Severity,
    ToolName,
    ZoneType,
)

__all__ = [
    "MAX_MESSAGE_CHARS",
    "MAX_STOPPED_MINUTES",
    "MIN_STOPPED_MINUTES",
    "ActiveAlert",
    "AssistantUnavailable",
    "ChatMessage",
    "DataUnavailable",
    "InvalidChatMessage",
    "InvalidToolArguments",
    "LimitExceeded",
    "OperatorSession",
    "Plate",
    "QuestionLimitReached",
    "Severity",
    "StoppedVehicle",
    "ToolName",
    "VehicleStatus",
    "ZoneRef",
    "ZoneType",
]
