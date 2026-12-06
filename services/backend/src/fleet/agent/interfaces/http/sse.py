"""Server-Sent Events of `POST /v1/chat`: one event per application event (api.md section 4)."""

import json
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import aclosing
from typing import Any

from fleet.agent.application.events import (
    AnswerChunk,
    ChatEvent,
    ConversationStarted,
    Done,
    Failed,
    ToolCalled,
    ToolFinished,
)

CONVERSATION = "conversation"
TOOL_CALL = "tool_call"
TOOL_RESULT = "tool_result"
TOKEN = "token"  # noqa: S105 - an SSE event name, not a credential
DONE = "done"
ERROR = "error"


def format_event(event: str, data: Mapping[str, Any]) -> bytes:
    """One SSE event. The JSON is a single line (newlines are escaped), so `data:` is one field."""
    return f"event: {event}\ndata: {json.dumps(dict(data))}\n\n".encode()


def _usage(event: Done) -> dict[str, int] | None:
    if event.input_tokens is None or event.output_tokens is None:
        return None
    return {"input_tokens": event.input_tokens, "output_tokens": event.output_tokens}


def encode(event: ChatEvent) -> bytes:
    match event:
        case ConversationStarted():
            return format_event(CONVERSATION, {"conversation_id": str(event.conversation_id)})
        case ToolCalled():
            return format_event(TOOL_CALL, {"name": event.name, "args": event.arguments})
        case ToolFinished():
            return format_event(TOOL_RESULT, {"name": event.name, "ok": event.ok})
        case AnswerChunk():
            return format_event(TOKEN, {"text": event.text})
        case Done():
            return format_event(DONE, {"usage": _usage(event)})
        case Failed():
            return format_event(ERROR, {"code": event.code.value, "message": event.message})


async def serve(events: AsyncGenerator[ChatEvent]) -> AsyncIterator[bytes]:
    """The stream of a question as bytes; closes the event source however the connection ends."""
    async with aclosing(events):
        async for event in events:
            yield encode(event)
