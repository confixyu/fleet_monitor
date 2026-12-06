"""Builds the chat model of the configured provider; a new provider is a new entry here."""

from collections.abc import Callable
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from fleet.agent.infrastructure.llm import anthropic_provider, openai_provider
from fleet.agent.infrastructure.llm.config import LlmConfig, UnsupportedProvider


@dataclass(frozen=True, slots=True)
class _Provider:
    build: Callable[[LlmConfig], BaseChatModel]
    transient_errors: tuple[type[BaseException], ...]


_PROVIDERS = {
    "openai": _Provider(openai_provider.build_model, openai_provider.TRANSIENT_ERRORS),
    "anthropic": _Provider(anthropic_provider.build_model, anthropic_provider.TRANSIENT_ERRORS),
}


class ModelFactory:
    def __init__(self, config: LlmConfig) -> None:
        self._config = config

    def _provider(self) -> _Provider:
        provider = _PROVIDERS.get(self._config.provider.strip().lower())
        if provider is None:
            raise UnsupportedProvider(f"no adapter for LLM provider {self._config.provider!r}")
        return provider

    def create(self) -> BaseChatModel:
        return self._provider().build(self._config)

    @property
    def transient_errors(self) -> tuple[type[BaseException], ...]:
        """The provider's errors that count as an outage for its circuit breaker."""
        return self._provider().transient_errors
