"""The runtime of an agent without a usable model: every question is `AssistantUnavailable`."""

from collections.abc import AsyncGenerator

from fleet.agent.application.events import ChatEvent
from fleet.agent.domain import AssistantUnavailable, ChatMessage, OperatorSession


class UnconfiguredRuntime:
    async def run(
        self, question: ChatMessage, session: OperatorSession
    ) -> AsyncGenerator[ChatEvent]:
        raise AssistantUnavailable("no language model is configured")
        yield  # pragma: no cover - makes this an async generator, like the real runtime
