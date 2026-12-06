"""The composition root: what is wired from settings, and the service without an LLM key."""

import time
from pathlib import Path

import httpx
import pytest

from fleet.agent.bootstrap import build_app
from fleet.shared.config import AgentSettings, ConfigurationError, load_agent_settings
from tests.support.lifespan import running
from tests.support.sse import parse_events
from tests.support.tokens import generate_key, public_pem
from tests.unit.agent.test_chat_api import ISSUER, KEY, ORIGIN, _headers

pytestmark = pytest.mark.unit

FAST_S = 1.0


def _settings(tmp_path: Path, **overrides: str) -> AgentSettings:
    key_path = tmp_path / "session_public.pem"
    key_path.write_bytes(public_pem(KEY))
    environ = {
        "FLEET_API_URL": "http://fleet-api:8000",
        "SESSION_JWT_PUBLIC_KEY_PATH": str(key_path),
        "JWT_ISSUER": ISSUER,
        "ALLOWED_ORIGIN": ORIGIN,
        **overrides,
    }
    return load_agent_settings(environ)


async def _chat_and_health(settings: AgentSettings) -> tuple[httpx.Response, httpx.Response, float]:
    app = build_app(settings)
    async with running(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            started = time.monotonic()
            chat = await http.post("/v1/chat", json={"message": "hello"}, headers=_headers())
            elapsed = time.monotonic() - started
            return chat, await http.get("/health"), elapsed


async def test_without_an_llm_key_the_service_starts_and_degrades(tmp_path: Path) -> None:
    chat, health, elapsed = await _chat_and_health(_settings(tmp_path))  # default provider

    events = parse_events(chat.content)
    assert chat.status_code == 200
    assert [e.event for e in events] == ["conversation", "error"]
    assert events[1].data["code"] == "assistant_unavailable"
    assert elapsed < FAST_S
    assert health.status_code == 200
    assert health.json()["status"] == "degraded"
    assert health.json()["components"]["llm"] == "not_configured"


async def test_a_key_without_a_model_is_also_not_configured(tmp_path: Path) -> None:
    settings = _settings(tmp_path, LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="a-key")
    _, health, _ = await _chat_and_health(settings)

    assert health.json()["components"]["llm"] == "not_configured"


async def test_a_configured_model_is_healthy_without_calling_the_provider(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path, LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="a-key", LLM_MODEL="some-model"
    )

    _, health, _ = await _chat_and_health(settings)

    assert health.json() == {"status": "ok", "components": {"llm": "ok", "fleet_api": "ok"}}


async def test_an_unsupported_provider_degrades_instead_of_stopping_the_service(
    tmp_path: Path,
) -> None:
    settings = _settings(
        tmp_path, LLM_PROVIDER="elsewhere", ANTHROPIC_API_KEY="a-key", LLM_MODEL="some-model"
    )

    chat, health, _ = await _chat_and_health(settings)

    assert parse_events(chat.content)[-1].data["code"] == "assistant_unavailable"
    assert health.json()["components"]["llm"] == "unsupported_provider"


async def test_the_session_key_of_another_issuer_is_not_accepted(tmp_path: Path) -> None:
    other = tmp_path / "other.pem"
    other.write_bytes(public_pem(generate_key()))
    chat, _, _ = await _chat_and_health(_settings(tmp_path, SESSION_JWT_PUBLIC_KEY_PATH=str(other)))

    assert chat.status_code == 401


def test_the_api_key_is_never_in_the_settings_repr_or_in_a_configuration_error(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, ANTHROPIC_API_KEY="super-secret-key")

    assert "super-secret-key" not in repr(settings)
    with pytest.raises(ConfigurationError) as error:
        load_agent_settings({"ANTHROPIC_API_KEY": "super-secret-key"})
    assert "super-secret-key" not in str(error.value)
    assert "FLEET_API_URL" in str(error.value)


def test_the_defaults_match_the_design(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    assert settings.agent_max_steps == 6
    assert settings.agent_deadline_s == 30.0
    assert settings.agent_tool_timeout_s == 5.0
    assert settings.agent_questions_per_minute == 10
    assert settings.breaker_failure_threshold == 5
    assert settings.breaker_reset_s == 30.0
    assert settings.fleet_api_timeout_s == 3.0
    assert settings.max_body_bytes == 1_048_576


@pytest.mark.parametrize(
    "environ",
    [
        {"LLM_PROVIDER": "openai", "LLM_MODEL": "some-model"},
        {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "a-key"},
        {"OPENAI_API_KEY": "a-key"},  # the default provider is openai, and it has no model
        {"LLM_PROVIDER": "openai", "LLM_MODEL": "m", "ANTHROPIC_API_KEY": "other-providers-key"},
    ],
    ids=["no-key", "no-model", "default-provider-no-model", "key-of-another-provider"],
)
async def test_openai_without_its_key_or_model_degrades_to_assistant_unavailable(
    tmp_path: Path, environ: dict[str, str]
) -> None:
    chat, health, elapsed = await _chat_and_health(_settings(tmp_path, **environ))

    assert parse_events(chat.content)[-1].data["code"] == "assistant_unavailable"
    assert health.json()["components"]["llm"] == "not_configured"
    assert elapsed < FAST_S


async def test_openai_is_the_default_provider_and_is_healthy_when_configured(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, OPENAI_API_KEY="a-key", LLM_MODEL="some-model")

    _, health, _ = await _chat_and_health(settings)

    assert settings.llm_provider == "openai"
    assert health.json()["components"]["llm"] == "ok"


def test_the_openai_key_is_never_in_the_settings_repr(tmp_path: Path) -> None:
    assert "openai-secret" not in repr(_settings(tmp_path, OPENAI_API_KEY="openai-secret"))


def test_an_llm_timeout_not_below_the_deadline_fails_to_load(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError) as error:
        _settings(tmp_path, LLM_TIMEOUT_S="40", AGENT_DEADLINE_S="30")
    assert "LLM_TIMEOUT_S" in str(error.value)
    with pytest.raises(ConfigurationError):
        _settings(tmp_path, LLM_TIMEOUT_S="30", AGENT_DEADLINE_S="30")


def test_an_llm_timeout_below_the_deadline_loads(tmp_path: Path) -> None:
    settings = _settings(tmp_path, LLM_TIMEOUT_S="20", AGENT_DEADLINE_S="30")

    assert settings.llm_timeout_s == 20.0
    assert settings.agent_max_tools_per_step == 4
