"""In-memory fakes of the agent ports and small builders of its values."""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime

from fleet.agent.application.events import ChatEvent
from fleet.agent.domain import (
    ActiveAlert,
    AssistantUnavailable,
    ChatMessage,
    DataUnavailable,
    OperatorSession,
    Plate,
    Severity,
    StoppedVehicle,
    VehicleStatus,
    ZoneRef,
    ZoneType,
)

SESSION = OperatorSession("operator-1", "session-token-value")
CRITICAL_ZONE = ZoneRef("North Port", "critical")


def stopped(number: int, minutes: int = 25) -> StoppedVehicle:
    return StoppedVehicle(f"SIM-{number:04d}", minutes, CRITICAL_ZONE)


def alert(number: int, severity: str = "critical") -> ActiveAlert:
    return ActiveAlert(
        f"SIM-{number:04d}",
        severity,
        "PROLONGED_STOP_IN_CRITICAL_ZONE",
        datetime(2026, 12, 5, 15, 0, tzinfo=UTC),
        CRITICAL_ZONE,
    )


class FakeFleetQuery:
    """Answers from lists, records what it was asked, and can be told the fleet is down."""

    def __init__(
        self,
        stopped_vehicles: Sequence[StoppedVehicle] = (),
        alerts: Sequence[ActiveAlert] = (),
        vehicle: VehicleStatus | None = None,
    ) -> None:
        self.stopped_vehicles = list(stopped_vehicles)
        self.alerts = list(alerts)
        self.vehicle = vehicle
        self.down = False
        self.calls: list[tuple[object, ...]] = []
        self.sessions: list[OperatorSession] = []

    def _record(self, session: OperatorSession, *call: object) -> None:
        if self.down:
            raise DataUnavailable("fleet-api is down")
        self.calls.append(call)
        self.sessions.append(session)

    async def find_stopped(
        self, min_minutes: int, zone_type: ZoneType | None, session: OperatorSession
    ) -> Sequence[StoppedVehicle]:
        self._record(session, "find_stopped", min_minutes, zone_type)
        return self.stopped_vehicles

    async def find_vehicle(self, plate: Plate, session: OperatorSession) -> VehicleStatus | None:
        self._record(session, "find_vehicle", plate.value)
        return self.vehicle

    async def list_alerts(
        self, severity: Severity | None, limit: int, session: OperatorSession
    ) -> Sequence[ActiveAlert]:
        self._record(session, "list_alerts", severity, limit)
        return self.alerts[:limit]


class FakeAgentRuntime:
    """Plays back the events it is given, then raises `error` if there is one."""

    def __init__(self, events: Sequence[ChatEvent] = (), error: Exception | None = None) -> None:
        self._events = list(events)
        self._error = error
        self.questions: list[ChatMessage] = []
        self.sessions: list[OperatorSession] = []

    async def run(
        self, question: ChatMessage, session: OperatorSession
    ) -> AsyncIterator[ChatEvent]:
        self.questions.append(question)
        self.sessions.append(session)
        for event in self._events:
            yield event
        if self._error is not None:
            raise self._error


class UnavailableRuntime(FakeAgentRuntime):
    def __init__(self) -> None:
        super().__init__(error=AssistantUnavailable("no model"))


class FakeQuestionLimiter:
    def __init__(self, allowed: bool = True, retry_after_s: int = 60) -> None:
        self.allowed = allowed
        self._retry_after_s = retry_after_s
        self.asked: list[str] = []

    @property
    def retry_after_s(self) -> int:
        return self._retry_after_s

    def allow(self, operator_id: str) -> bool:
        self.asked.append(operator_id)
        return self.allowed


class SequentialIds:
    def __init__(self) -> None:
        self._next = 1

    def new_id(self) -> uuid.UUID:
        value = uuid.UUID(int=self._next)
        self._next += 1
        return value
