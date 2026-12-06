"""HTTP contract of the agent (Pydantic lives only in `interfaces`)."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

from fleet.agent.domain import MAX_MESSAGE_CHARS


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    conversation_id: uuid.UUID | None = None
