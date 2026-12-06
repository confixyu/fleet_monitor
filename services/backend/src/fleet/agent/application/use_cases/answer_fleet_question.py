"""Use case: answer one question about the fleet."""

import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field

from fleet.agent.application.events import (
    ChatEvent,
    ConversationStarted,
    Done,
    Failed,
    FailureCode,
    ToolCalled,
)
from fleet.agent.application.ports import AgentRuntime, IdGenerator, QuestionLimiter
from fleet.agent.domain import (
    AssistantUnavailable,
    ChatMessage,
    DataUnavailable,
    LimitExceeded,
    OperatorSession,
    QuestionLimitReached,
)
from fleet.shared.clock import Clock
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)

# What the operator reads when a question fails; no internal detail (control B5).
_FAILURE_MESSAGES = {
    FailureCode.ASSISTANT_UNAVAILABLE: "The assistant is not available right now. Try again later.",
    FailureCode.DATA_UNAVAILABLE: "Fleet data is not available right now. Try again later.",
    FailureCode.LIMIT_EXCEEDED: "The question needed too many steps or too much time.",
}


@dataclass(slots=True)
class _Outcome:
    """What gets logged about a question: counts and names, never text (control A4)."""

    tools: list[str] = field(default_factory=list)
    code: str = "ok"
    input_tokens: int | None = None
    output_tokens: int | None = None


def _failed(code: FailureCode) -> Failed:
    return Failed(code, _FAILURE_MESSAGES[code])


class AnswerFleetQuestion:
    def __init__(
        self, runtime: AgentRuntime, limiter: QuestionLimiter, ids: IdGenerator, clock: Clock
    ) -> None:
        self._runtime = runtime
        self._limiter = limiter
        self._ids = ids
        self._clock = clock

    async def execute(
        self, question: ChatMessage, session: OperatorSession, conversation_id: uuid.UUID | None
    ) -> AsyncGenerator[ChatEvent]:
        """Check the operator's budget now, then hand back the stream of events.

        Raises `QuestionLimitReached` before any event exists, so the caller can still answer 429.
        """
        if not self._limiter.allow(session.operator_id):
            log_event(logger, "question_rate_limited", level=logging.WARNING)
            raise QuestionLimitReached(self._limiter.retry_after_s)
        return self._stream(question, session, conversation_id or self._ids.new_id())

    async def _stream(
        self, question: ChatMessage, session: OperatorSession, conversation_id: uuid.UUID
    ) -> AsyncGenerator[ChatEvent]:
        started = self._clock.now()
        outcome = _Outcome()
        yield ConversationStarted(conversation_id)
        try:
            # Closed explicitly: a client that leaves must stop the model and tool calls now.
            async with aclosing(self._runtime.run(question, session)) as run:
                async for event in run:
                    self._note(outcome, event)
                    yield event
        except (AssistantUnavailable, DataUnavailable, LimitExceeded) as exc:
            code = _CODES[type(exc)]
            outcome.code = code.value
            yield _failed(code)
        except Exception as exc:  # noqa: BLE001 - any other failure must not break the stream
            log_event(logger, "question_failed", level=logging.ERROR, error_type=type(exc).__name__)
            outcome.code = FailureCode.ASSISTANT_UNAVAILABLE.value
            yield _failed(FailureCode.ASSISTANT_UNAVAILABLE)
        finally:
            log_event(
                logger,
                "question_finished",
                outcome=outcome.code,
                tools=outcome.tools,
                duration_s=round((self._clock.now() - started).total_seconds(), 3),
                input_tokens=outcome.input_tokens,
                output_tokens=outcome.output_tokens,
            )

    @staticmethod
    def _note(outcome: _Outcome, event: ChatEvent) -> None:
        if isinstance(event, ToolCalled):
            outcome.tools.append(event.name)
        elif isinstance(event, Done):
            outcome.input_tokens = event.input_tokens
            outcome.output_tokens = event.output_tokens


_CODES: dict[type[Exception], FailureCode] = {
    AssistantUnavailable: FailureCode.ASSISTANT_UNAVAILABLE,
    DataUnavailable: FailureCode.DATA_UNAVAILABLE,
    LimitExceeded: FailureCode.LIMIT_EXCEEDED,
}
