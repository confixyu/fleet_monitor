"""The OpenAI adapter: the only module that imports this provider's SDK (ADR-008, ADR-019)."""

import openai
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from fleet.agent.infrastructure.llm.config import LlmConfig

# Timeouts and connection errors (`APITimeoutError` is an `APIConnectionError`), 5xx and 429.
# A 400 or a 401 would fail the same way next time, so they must not open the breaker.
TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    openai.APIConnectionError,
    openai.InternalServerError,
    openai.RateLimitError,
)


def build_model(config: LlmConfig) -> BaseChatModel:
    return ChatOpenAI(
        model=config.model,
        api_key=SecretStr(config.api_key),
        timeout=config.timeout_s,
        max_completion_tokens=config.max_output_tokens,
        max_retries=0,  # our own retry policy and the breaker decide, not the SDK
    )
