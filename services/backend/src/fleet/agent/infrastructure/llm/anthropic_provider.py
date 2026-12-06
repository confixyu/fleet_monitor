"""The Anthropic adapter: the only module that imports the provider's SDK (ADR-008)."""

import anthropic
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr

from fleet.agent.infrastructure.llm.config import LlmConfig

# Outages that say nothing about our request: timeouts and connection errors (`APITimeoutError`
# is an `APIConnectionError`), 5xx including 529 overloaded, and 429 rate limits. A 400 or a 401
# would fail the same way next time, so they must not open the breaker.
TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
    anthropic.RateLimitError,
)


def build_model(config: LlmConfig) -> BaseChatModel:
    return ChatAnthropic(
        model_name=config.model,
        api_key=SecretStr(config.api_key),
        timeout=config.timeout_s,
        max_tokens_to_sample=config.max_output_tokens,
        stop=None,  # the stubs of the SDK list the alias as required
        max_retries=0,  # our own retry policy and the breaker decide, not the SDK
    )
