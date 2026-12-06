"""Ports of the agent (small, defined where they are used). `Clock` comes from `fleet.shared`."""

import uuid
from collections.abc import AsyncGenerator, Sequence
from typing import Protocol

from fleet.agent.application.events import ChatEvent
from fleet.agent.domain import (
    ActiveAlert,
    ChatMessage,
    OperatorSession,
    Plate,
    Severity,
    StoppedVehicle,
    VehicleStatus,
    ZoneType,
)


class FleetQueryPort(Protocol):
    """Read-only questions to `fleet-api`, asked with the operator's own session."""

    async def find_stopped(
        self, min_minutes: int, zone_type: ZoneType | None, session: OperatorSession
    ) -> Sequence[StoppedVehicle]:
        """Vehicles stopped for at least `min_minutes`; raises `DataUnavailable` on failure."""
        ...

    async def find_vehicle(self, plate: Plate, session: OperatorSession) -> VehicleStatus | None:
        """The vehicle with this exact plate, or `None`; raises `DataUnavailable` on failure."""
        ...

    async def list_alerts(
        self, severity: Severity | None, limit: int, session: OperatorSession
    ) -> Sequence[ActiveAlert]:
        """Open alerts, most recent first; raises `DataUnavailable` on failure."""
        ...


class AgentRuntime(Protocol):
    def run(self, question: ChatMessage, session: OperatorSession) -> AsyncGenerator[ChatEvent]:
        """Answer one question, yielding tool and answer events.

        Raises `AssistantUnavailable` or `LimitExceeded` instead of yielding a failure.
        """
        ...


class QuestionLimiter(Protocol):
    @property
    def retry_after_s(self) -> int:
        """Seconds a refused operator should wait before asking again."""
        ...

    def allow(self, operator_id: str) -> bool:
        """Record a question of `operator_id`; False when its budget is used."""
        ...


class IdGenerator(Protocol):
    def new_id(self) -> uuid.UUID: ...
