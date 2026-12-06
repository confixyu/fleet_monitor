"""`AgentRuntime` on LangGraph: runs the graph for one question and streams its events."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from typing import Any, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.types import StreamMode

from fleet.agent.application.events import ChatEvent
from fleet.agent.application.tools import Tool
from fleet.agent.domain import ChatMessage, LimitExceeded, OperatorSession
from fleet.agent.infrastructure.agent_runtime.event_translation import EventTranslator
from fleet.agent.infrastructure.agent_runtime.graph import SESSION_KEY, build_graph, recursion_limit
from fleet.agent.infrastructure.agent_runtime.runtime_config import RuntimeConfig
from fleet.agent.infrastructure.agent_runtime.system_prompt import (
    load_prompt_template,
    render_system_prompt,
)
from fleet.shared.clock import Clock
from fleet.shared.resilience import CircuitBreaker

# `messages` carries the model's tokens; `updates` carries what each node produced.
STREAM_MODES: list[StreamMode] = ["messages", "updates"]


class LangGraphRuntime:
    def __init__(
        self,
        model: BaseChatModel,
        tools: Sequence[Tool],
        breaker: CircuitBreaker,
        clock: Clock,
        config: RuntimeConfig,
    ) -> None:
        self._graph = build_graph(model, tools, breaker, config.max_steps, config.tool_timeout_s)
        self._clock = clock
        self._config = config
        self._template = load_prompt_template()

    async def run(
        self, question: ChatMessage, session: OperatorSession
    ) -> AsyncGenerator[ChatEvent]:
        """Raises `AssistantUnavailable` or `LimitExceeded` (steps or total time)."""
        prompt = render_system_prompt(self._template, self._clock.now(), self._config)
        translator = EventTranslator()
        run_config = RunnableConfig(
            configurable={SESSION_KEY: session},
            recursion_limit=recursion_limit(self._config.max_steps),
        )
        initial = {
            "messages": [SystemMessage(prompt), HumanMessage(question.text)],
            "steps": 0,
            "limit_exceeded": False,
        }
        try:
            async with asyncio.timeout(self._config.deadline_s) as deadline:
                # `astream` is an async generator; its stubs say plain async iterator.
                stream = cast(
                    AsyncGenerator[Any],
                    self._graph.astream(initial, run_config, stream_mode=STREAM_MODES),
                )
                async with aclosing(stream) as items:  # closed at once if the caller leaves
                    async for mode, data in items:
                        for event in translator.translate(mode, data):
                            yield event
        except TimeoutError:
            if not deadline.expired():  # a timeout of something else is not this limit
                raise
            raise LimitExceeded("the question used all its time") from None
        except GraphRecursionError:
            raise LimitExceeded("the question used all its steps") from None
        yield translator.finish()
