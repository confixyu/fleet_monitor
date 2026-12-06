"""AnswerFleetQuestion: event order, per-operator limit, and translation of failures."""

import asyncio
import io
import logging
import uuid
from collections.abc import AsyncIterator, Iterator

import pytest

from fleet.agent.application.events import (
    AnswerChunk,
    ChatEvent,
    ConversationStarted,
    Done,
    Failed,
    FailureCode,
    ToolCalled,
    ToolFinished,
)
from fleet.agent.application.use_cases.answer_fleet_question import AnswerFleetQuestion
from fleet.agent.domain import (
    AssistantUnavailable,
    ChatMessage,
    DataUnavailable,
    LimitExceeded,
    QuestionLimitReached,
)
from fleet.agent.infrastructure.in_memory_question_limiter import InMemoryQuestionLimiter
from fleet.shared.logging import configure_logging
from tests.fakes.agent import (
    SESSION,
    FakeAgentRuntime,
    FakeQuestionLimiter,
    SequentialIds,
    UnavailableRuntime,
)
from tests.fakes.clock import T0, FixedClock

pytestmark = pytest.mark.unit

QUESTION = ChatMessage("Which vehicles are stopped in critical zones for more than 20 minutes?")
HAPPY_RUN: list[ChatEvent] = [
    ToolCalled("find_stopped_vehicles", {"min_minutes": 20, "zone_type": "critical"}),
    ToolFinished("find_stopped_vehicles", True),
    AnswerChunk("SIM-0001 "),
    AnswerChunk("is stopped."),
    Done(10, 4),
]


def _use_case(
    runtime: FakeAgentRuntime, limiter: FakeQuestionLimiter | None = None
) -> AnswerFleetQuestion:
    return AnswerFleetQuestion(
        runtime, limiter or FakeQuestionLimiter(), SequentialIds(), FixedClock(T0)
    )


async def _collect(
    use_case: AnswerFleetQuestion, conversation_id: uuid.UUID | None = None
) -> list[ChatEvent]:
    return [e async for e in await use_case.execute(QUESTION, SESSION, conversation_id)]


async def test_the_events_come_in_order_starting_with_the_conversation() -> None:
    runtime = FakeAgentRuntime(HAPPY_RUN)

    events = await _collect(_use_case(runtime))

    assert events == [ConversationStarted(uuid.UUID(int=1)), *HAPPY_RUN]
    assert runtime.questions == [QUESTION]
    assert runtime.sessions == [SESSION]


async def test_a_conversation_id_given_by_the_caller_is_kept() -> None:
    given = uuid.UUID(int=77)

    events = await _collect(_use_case(FakeAgentRuntime(HAPPY_RUN)), given)

    assert events[0] == ConversationStarted(given)


async def test_the_question_is_not_asked_when_the_operator_is_over_the_limit() -> None:
    runtime = FakeAgentRuntime(HAPPY_RUN)
    limiter = FakeQuestionLimiter(allowed=False, retry_after_s=42)

    with pytest.raises(QuestionLimitReached) as refused:
        await _use_case(runtime, limiter).execute(QUESTION, SESSION, None)

    assert refused.value.retry_after_s == 42
    assert limiter.asked == [SESSION.operator_id]
    assert runtime.questions == []


async def test_the_eleventh_question_in_a_minute_is_refused_and_the_window_slides() -> None:
    clock = FixedClock(T0)
    use_case = AnswerFleetQuestion(
        FakeAgentRuntime(HAPPY_RUN),
        InMemoryQuestionLimiter(clock, 10, 60.0),
        SequentialIds(),
        clock,
    )

    for _ in range(10):
        await _collect(use_case)
    with pytest.raises(QuestionLimitReached):
        await use_case.execute(QUESTION, SESSION, None)
    clock.advance(61)

    assert len(await _collect(use_case)) == len(HAPPY_RUN) + 1


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (AssistantUnavailable("down"), FailureCode.ASSISTANT_UNAVAILABLE),
        (DataUnavailable("down"), FailureCode.DATA_UNAVAILABLE),
        (LimitExceeded("steps"), FailureCode.LIMIT_EXCEEDED),
        (RuntimeError("boom at /srv/app/x.py"), FailureCode.ASSISTANT_UNAVAILABLE),
    ],
)
async def test_failures_of_the_runtime_end_the_stream_with_a_failed_event(
    error: Exception, code: FailureCode
) -> None:
    events = await _collect(_use_case(FakeAgentRuntime([ToolCalled("x", {})], error=error)))

    failed = events[-1]
    assert isinstance(failed, Failed)
    assert failed.code is code
    assert "boom" not in failed.message
    assert "/srv" not in failed.message
    assert not any(isinstance(e, Done) for e in events)


async def test_an_unavailable_assistant_answers_with_assistant_unavailable() -> None:
    events = await _collect(_use_case(UnavailableRuntime()))

    assert [type(e) for e in events] == [ConversationStarted, Failed]


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="agent", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


async def test_a4_the_logs_name_the_tools_but_never_the_question_or_the_answer(
    log_stream: io.StringIO,
) -> None:
    secret_question = ChatMessage("my secret question about SIM-9999")
    events: list[ChatEvent] = [*HAPPY_RUN[:2], AnswerChunk("private answer text"), Done(1, 2)]
    use_case = _use_case(FakeAgentRuntime(events))

    _ = [e async for e in await use_case.execute(secret_question, SESSION, None)]

    logs = log_stream.getvalue()
    assert "find_stopped_vehicles" in logs
    for forbidden in ("secret question", "SIM-9999", "private answer", SESSION.token):
        assert forbidden not in logs


class ClosableRuntime:
    """Yields one event and then waits; records whether its generator was closed."""

    def __init__(self) -> None:
        self.closed = False

    async def run(self, question: ChatMessage, session: object) -> AsyncIterator[ChatEvent]:
        try:
            yield AnswerChunk("first")
            await asyncio.Event().wait()
        finally:
            self.closed = True


async def test_closing_the_stream_closes_the_runtime_at_once() -> None:
    runtime = ClosableRuntime()
    stream = await AnswerFleetQuestion(
        runtime,  # type: ignore[arg-type]
        FakeQuestionLimiter(),
        SequentialIds(),
        FixedClock(T0),
    ).execute(QUESTION, SESSION, None)
    assert isinstance(await anext(stream), ConversationStarted)
    assert await anext(stream) == AnswerChunk("first")

    await stream.aclose()  # the client went away

    assert runtime.closed is True
