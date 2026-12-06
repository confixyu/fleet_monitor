"""Turns what the graph streams into the agent's events (and stops it when the guard says so)."""

from collections.abc import Iterator, Mapping
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from fleet.agent.application.events import (
    AnswerChunk,
    ChatEvent,
    Done,
    ToolCalled,
    ToolFinished,
)
from fleet.agent.domain import LimitExceeded
from fleet.agent.infrastructure.agent_runtime.graph import AGENT, GUARD, TOOLS


def _text_of(content: str | list[str | dict[str, Any]]) -> str:
    """The text of a message; providers may send a list of typed blocks instead of a string."""
    if isinstance(content, str):
        return content
    return "".join(
        block if isinstance(block, str) else str(block.get("text", ""))
        for block in content
        if isinstance(block, str) or block.get("type") == "text"
    )


class EventTranslator:
    """One per question: remembers whether the current model reply already streamed its text."""

    def __init__(self) -> None:
        self._streamed = False
        self._input_tokens: int | None = None
        self._output_tokens: int | None = None

    def translate(self, mode: str, data: Any) -> Iterator[ChatEvent]:
        """Events of one item of `stream_mode=["messages", "updates"]`."""
        if mode == "messages":
            yield from self._token(*data)
        elif mode == "updates":
            for node, update in data.items():
                yield from self._update(node, update)

    def finish(self) -> Done:
        return Done(self._input_tokens, self._output_tokens)

    def _token(self, chunk: Any, metadata: Mapping[str, Any]) -> Iterator[ChatEvent]:
        if metadata.get("langgraph_node") == AGENT and isinstance(chunk, AIMessageChunk):
            text = _text_of(chunk.content)
            if text:
                self._streamed = True
                yield AnswerChunk(text)

    def _update(self, node: str, update: Mapping[str, Any]) -> Iterator[ChatEvent]:
        if node == GUARD and update.get("limit_exceeded"):
            raise LimitExceeded("the question used all its steps")
        if node == AGENT:
            yield from self._reply(update["messages"][-1])
        elif node == TOOLS:
            for message in update["messages"]:
                if isinstance(message, ToolMessage):
                    yield ToolFinished(message.name or "", message.status == "success")

    def _reply(self, reply: AIMessage) -> Iterator[ChatEvent]:
        usage = reply.usage_metadata
        if usage is not None:
            self._input_tokens = (self._input_tokens or 0) + usage["input_tokens"]
            self._output_tokens = (self._output_tokens or 0) + usage["output_tokens"]
        text = _text_of(reply.content)
        if text and not self._streamed:  # the model did not stream: the whole text, at once
            yield AnswerChunk(text)
        self._streamed = False
        for call in reply.tool_calls:
            yield ToolCalled(call["name"], call["args"])
