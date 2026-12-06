"""What answering a question emits, in order. `interfaces` turns each into one SSE event."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class FailureCode(StrEnum):
    ASSISTANT_UNAVAILABLE = "assistant_unavailable"
    DATA_UNAVAILABLE = "data_unavailable"
    LIMIT_EXCEEDED = "limit_exceeded"


@dataclass(frozen=True, slots=True)
class ConversationStarted:
    conversation_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class ToolCalled:
    name: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class ToolFinished:
    """Whether the tool worked; never its data (RF-32)."""

    name: str
    ok: bool


@dataclass(frozen=True, slots=True)
class AnswerChunk:
    text: str


@dataclass(frozen=True, slots=True)
class Done:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class Failed:
    code: FailureCode
    message: str


ChatEvent = ConversationStarted | ToolCalled | ToolFinished | AnswerChunk | Done | Failed
