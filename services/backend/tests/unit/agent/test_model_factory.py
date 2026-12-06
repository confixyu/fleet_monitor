"""ModelFactory: provider and model only from configuration (RNF-10, ADR-008)."""

import re
from pathlib import Path

import anthropic
import openai
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

from fleet.agent.infrastructure.llm import LlmConfig, ModelFactory, UnsupportedProvider

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[3] / "src" / "fleet"
# What the factory is given; any value works, the code must never supply one itself.
CONFIGURED_MODEL = "model-from-configuration"


def _config(provider: str = "anthropic", **overrides: object) -> LlmConfig:
    values: dict[str, object] = {
        "provider": provider,
        "model": CONFIGURED_MODEL,
        "api_key": "test-key-not-real",
        "timeout_s": 20.0,
        "max_output_tokens": 1024,
    }
    values.update(overrides)
    return LlmConfig(**values)  # type: ignore[arg-type]


def test_the_anthropic_model_gets_its_model_timeout_and_tokens_from_the_configuration() -> None:
    model = ModelFactory(_config()).create()

    assert isinstance(model, ChatAnthropic)
    assert model.model == CONFIGURED_MODEL
    assert model.max_tokens == 1024
    assert model.default_request_timeout == 20.0
    assert model.max_retries == 0  # retries and the breaker are ours, not the SDK's


def test_the_api_key_is_not_shown_by_the_config_repr() -> None:
    assert "test-key-not-real" not in repr(_config())


def test_an_unsupported_provider_is_refused() -> None:
    with pytest.raises(UnsupportedProvider):
        ModelFactory(_config("somewhere-else")).create()


def test_the_provider_name_is_not_case_sensitive() -> None:
    assert isinstance(ModelFactory(_config("Anthropic")).create(), ChatAnthropic)


def test_only_outages_of_the_provider_count_for_its_breaker() -> None:
    transient = ModelFactory(_config()).transient_errors

    assert issubclass(anthropic.APITimeoutError, transient)
    assert issubclass(anthropic.APIConnectionError, transient)
    assert issubclass(anthropic.InternalServerError, transient)
    assert issubclass(anthropic.OverloadedError, transient)
    assert issubclass(anthropic.RateLimitError, transient)
    assert not issubclass(anthropic.AuthenticationError, transient)
    assert not issubclass(anthropic.BadRequestError, transient)


def test_no_model_id_is_written_in_the_code() -> None:
    model_id = re.compile(r"claude-[a-z0-9]|\bgpt-[a-z0-9]|\bo[0-9]\b", re.IGNORECASE)
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*")
        if path.suffix in {".py", ".md"} and model_id.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []


def test_the_openai_model_gets_its_model_timeout_and_tokens_from_the_configuration() -> None:
    model = ModelFactory(_config("openai")).create()

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == CONFIGURED_MODEL
    assert model.max_tokens == 1024
    assert model.request_timeout == 20.0
    assert model.max_retries == 0


def test_only_outages_of_openai_count_for_its_breaker() -> None:
    transient = ModelFactory(_config("openai")).transient_errors

    for error in (
        openai.APITimeoutError,
        openai.APIConnectionError,
        openai.InternalServerError,
        openai.RateLimitError,
    ):
        assert issubclass(error, transient)
    assert not issubclass(openai.AuthenticationError, transient)
    assert not issubclass(openai.BadRequestError, transient)
