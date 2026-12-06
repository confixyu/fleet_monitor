"""The graph: guard -> agent -> tools -> guard. The only module that builds LangGraph nodes."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph

from fleet.agent.application.tools import Tool, ToolResult
from fleet.agent.application.tools.tool import failure
from fleet.agent.domain import AssistantUnavailable, OperatorSession
from fleet.agent.infrastructure.agent_runtime.tool_bridge import delimit, model_tool
from fleet.shared.logging import log_event
from fleet.shared.resilience import CircuitBreaker, CircuitOpen

logger = logging.getLogger(__name__)

GUARD = "guard"
AGENT = "agent"
TOOLS = "tools"
SESSION_KEY = "session"
# Nodes run per loop (guard, agent, tools) plus the last guard and agent: a net under the guard.
NODES_PER_STEP = 3
RECURSION_MARGIN = 3


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    steps: int
    limit_exceeded: bool


def recursion_limit(max_steps: int) -> int:
    return NODES_PER_STEP * max_steps + RECURSION_MARGIN


class AgentNodes:
    """The three nodes. Every model call goes through the LLM circuit breaker."""

    def __init__(
        self,
        model: Runnable[Any, AIMessage],
        tools: Mapping[str, Tool],
        breaker: CircuitBreaker,
        max_steps: int,
        tool_timeout_s: float,
    ) -> None:
        self._model = model
        self._tools = tools
        self._breaker = breaker
        self._max_steps = max_steps
        self._tool_timeout_s = tool_timeout_s

    def guard(self, state: AgentState) -> dict[str, Any]:
        return {"limit_exceeded": state["steps"] >= self._max_steps}

    def after_guard(self, state: AgentState) -> str:
        return END if state["limit_exceeded"] else AGENT

    async def agent(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        try:
            reply = await self._breaker.call(lambda: self._model.ainvoke(state["messages"], config))
        except CircuitOpen:
            raise AssistantUnavailable("the language model circuit breaker is open") from None
        except Exception as exc:
            log_event(
                logger, "llm_call_failed", level=logging.WARNING, error_type=type(exc).__name__
            )
            raise AssistantUnavailable("the language model call failed") from None
        return {"messages": [reply], "steps": state["steps"] + 1}

    @staticmethod
    def after_agent(state: AgentState) -> str:
        last = state["messages"][-1]
        return TOOLS if isinstance(last, AIMessage) and last.tool_calls else END

    async def tools(self, state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        session: OperatorSession = config["configurable"][SESSION_KEY]
        last = state["messages"][-1]
        assert isinstance(last, AIMessage)  # noqa: S101 - routed here only after tool calls
        return {"messages": [await self._run(call, session) for call in last.tool_calls]}

    async def _run(self, call: Mapping[str, Any], session: OperatorSession) -> ToolMessage:
        name = str(call["name"])
        arguments = call["args"] if isinstance(call["args"], dict) else {}
        result = await self._execute(name, arguments, session)
        return ToolMessage(
            content=delimit(result),
            tool_call_id=call["id"],
            name=name,
            status="success" if result.ok else "error",
        )

    async def _execute(
        self, name: str, arguments: Mapping[str, object], session: OperatorSession
    ) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return failure("unknown_tool", f"There is no tool named {name!r}.")
        try:
            async with asyncio.timeout(self._tool_timeout_s):
                return await tool.run(arguments, session)
        except TimeoutError:
            log_event(logger, "tool_timed_out", level=logging.WARNING, tool=name)
            return failure("data_unavailable", "The tool took too long (datos no disponibles).")


def build_graph(
    model: BaseChatModel,
    tools: Sequence[Tool],
    breaker: CircuitBreaker,
    max_steps: int,
    tool_timeout_s: float,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    bound = model.bind_tools([model_tool(tool.spec) for tool in tools])
    nodes = AgentNodes(
        bound, {tool.spec.name.value: tool for tool in tools}, breaker, max_steps, tool_timeout_s
    )
    graph = StateGraph(AgentState)
    graph.add_node(GUARD, nodes.guard)
    graph.add_node(AGENT, nodes.agent)
    graph.add_node(TOOLS, nodes.tools)
    graph.add_edge(START, GUARD)
    graph.add_conditional_edges(GUARD, nodes.after_guard, [AGENT, END])
    graph.add_conditional_edges(AGENT, nodes.after_agent, [TOOLS, END])
    graph.add_edge(TOOLS, GUARD)
    return graph.compile()
