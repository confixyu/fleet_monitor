"""Value objects of the agent: validated at construction, immutable, framework-free."""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from fleet.agent.domain.errors import InvalidChatMessage, InvalidToolArguments

MAX_MESSAGE_CHARS = 1000
_PLATE_PATTERN = re.compile(r"[A-Z0-9-]{3,10}")
MIN_STOPPED_MINUTES = 1
MAX_STOPPED_MINUTES = 1440  # one day, as in `fleet-api`


class ToolName(StrEnum):
    FIND_STOPPED_VEHICLES = "find_stopped_vehicles"
    GET_VEHICLE_STATUS = "get_vehicle_status"
    LIST_ACTIVE_ALERTS = "list_active_alerts"


class ZoneType(StrEnum):
    CRITICAL = "critical"
    RESTRICTED = "restricted"
    DEPOT = "depot"


class Severity(StrEnum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """What the operator asks: 1 to 1.000 characters, not only blanks."""

    text: str

    def __post_init__(self) -> None:
        if not self.text.strip() or len(self.text) > MAX_MESSAGE_CHARS:
            raise InvalidChatMessage(f"message must have 1 to {MAX_MESSAGE_CHARS} characters")


@dataclass(frozen=True, slots=True)
class Plate:
    value: str

    def __post_init__(self) -> None:
        if not _PLATE_PATTERN.fullmatch(self.value):
            raise InvalidToolArguments("plate must match ^[A-Z0-9-]{3,10}$")


@dataclass(frozen=True, slots=True)
class OperatorSession:
    """Who asks and the session token forwarded to `fleet-api`; the token is never in a repr."""

    operator_id: str
    token: str = field(repr=False)
