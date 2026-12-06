"""Composition root of `agent`: the only place that instantiates adapters (ADR-018)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.agent.application.ports import AgentRuntime
from fleet.agent.application.tools import (
    FindStoppedVehicles,
    GetVehicleStatus,
    ListActiveAlerts,
    Tool,
)
from fleet.agent.application.use_cases import AnswerFleetQuestion
from fleet.agent.infrastructure.agent_runtime import LangGraphRuntime, RuntimeConfig
from fleet.agent.infrastructure.http_fleet_query import (
    FleetApiTransientError,
    HttpFleetQuery,
    HttpFleetQueryConfig,
)
from fleet.agent.infrastructure.in_memory_question_limiter import InMemoryQuestionLimiter
from fleet.agent.infrastructure.llm import LlmConfig, ModelFactory, UnsupportedProvider
from fleet.agent.infrastructure.unconfigured_runtime import UnconfiguredRuntime
from fleet.agent.infrastructure.uuid_generator import UuidGenerator
from fleet.agent.interfaces.http.app import create_app
from fleet.agent.interfaces.http.dependencies import AgentDependencies, HttpConfig
from fleet.shared.clock import Clock, SystemClock
from fleet.shared.config import AgentSettings, load_agent_settings
from fleet.shared.logging import configure_logging, log_event
from fleet.shared.resilience import BackoffPolicy, CircuitBreaker, CircuitState
from fleet.shared.security import SessionTokenVerifier

SERVICE_NAME = "agent"
HEALTHY = "ok"
NOT_CONFIGURED = "not_configured"
UNSUPPORTED_PROVIDER = "unsupported_provider"
# One retry of a fleet-api call: two attempts in all, inside the tool's time budget.
FLEET_API_ATTEMPTS = 2
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Assistant:
    """The runtime, the breaker of its model, and whether the model is usable at all."""

    runtime: AgentRuntime
    breaker: CircuitBreaker
    state: str


def _breaker(
    settings: AgentSettings, clock: Clock, transient: tuple[type[BaseException], ...]
) -> CircuitBreaker:
    return CircuitBreaker(
        clock, settings.breaker_failure_threshold, settings.breaker_reset_s, transient
    )


def _breaker_state(breaker: CircuitBreaker) -> str:
    state = breaker.state
    return HEALTHY if state is CircuitState.CLOSED else f"circuit_{state.value}"


def _api_key(settings: AgentSettings) -> str:
    """The key of the chosen provider; the other provider's key is never handed on."""
    keys = {"openai": settings.openai_api_key, "anthropic": settings.anthropic_api_key}
    key = keys.get(settings.llm_provider.strip().lower())
    return "" if key is None else key.get_secret_value()


def _build_assistant(settings: AgentSettings, tools: Sequence[Tool], clock: Clock) -> _Assistant:
    factory = ModelFactory(
        LlmConfig(
            provider=settings.llm_provider,
            model=settings.llm_model,
            api_key=_api_key(settings),
            timeout_s=settings.llm_timeout_s,
            max_output_tokens=settings.llm_max_output_tokens,
        )
    )
    try:
        breaker = _breaker(settings, clock, factory.transient_errors)
    except UnsupportedProvider:
        log_event(logger, "llm_provider_unsupported", level=logging.ERROR)
        return _Assistant(
            UnconfiguredRuntime(), _breaker(settings, clock, ()), UNSUPPORTED_PROVIDER
        )
    if not _api_key(settings) or not settings.llm_model:
        log_event(logger, "llm_not_configured", level=logging.WARNING)
        return _Assistant(UnconfiguredRuntime(), breaker, NOT_CONFIGURED)
    config = RuntimeConfig(
        max_steps=settings.agent_max_steps,
        deadline_s=settings.agent_deadline_s,
        tool_timeout_s=settings.agent_tool_timeout_s,
        stop_alert_minutes=settings.stop_alert_minutes,
        offline_after_minutes=settings.offline_after_minutes,
        max_tools_per_step=settings.agent_max_tools_per_step,
    )
    return _Assistant(
        LangGraphRuntime(factory.create(), tools, breaker, clock, config), breaker, HEALTHY
    )


def _build_fleet_query(
    settings: AgentSettings, client: httpx.AsyncClient, breaker: CircuitBreaker
) -> HttpFleetQuery:
    config = HttpFleetQueryConfig(
        base_url=settings.fleet_api_url.rstrip("/"),
        request_timeout_s=settings.fleet_api_timeout_s,
        budget_s=settings.agent_tool_timeout_s,
        retry=BackoffPolicy(
            settings.fleet_api_retry_base_s, settings.fleet_api_retry_max_s, FLEET_API_ATTEMPTS
        ),
    )
    return HttpFleetQuery(client, config, breaker)


def build_app(settings: AgentSettings) -> ASGIApp:
    """Wire the service. The HTTP client to `fleet-api` closes with the lifespan."""
    clock = SystemClock()
    fleet_breaker = _breaker(settings, clock, (FleetApiTransientError,))
    client = httpx.AsyncClient(timeout=httpx.Timeout(settings.fleet_api_timeout_s))
    fleet = _build_fleet_query(settings, client, fleet_breaker)
    tools: Sequence[Tool] = (
        FindStoppedVehicles(fleet),
        GetVehicleStatus(fleet),
        ListActiveAlerts(fleet),
    )
    assistant = _build_assistant(settings, tools, clock)
    public_key = Path(settings.session_jwt_public_key_path).read_bytes()

    def components() -> Mapping[str, str]:
        llm = _breaker_state(assistant.breaker) if assistant.state == HEALTHY else assistant.state
        return {"llm": llm, "fleet_api": _breaker_state(fleet_breaker)}

    deps = AgentDependencies(
        answer=AnswerFleetQuestion(
            assistant.runtime,
            InMemoryQuestionLimiter(
                clock, settings.agent_questions_per_minute, settings.agent_question_window_s
            ),
            UuidGenerator(),
            clock,
        ),
        session_verifier=SessionTokenVerifier(
            public_key, settings.jwt_issuer, settings.session_jwt_audience
        ),
        components=components,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log_event(logger, "agent_ready", llm=assistant.state)
        try:
            yield
        finally:
            try:
                async with asyncio.timeout(settings.shutdown_close_timeout_s):
                    await client.aclose()
            except TimeoutError:
                log_event(logger, "shutdown_close_timed_out", level=logging.ERROR, resource="http")

    return create_app(HttpConfig(settings.max_body_bytes, settings.allowed_origin), deps, lifespan)


def create_production_app() -> ASGIApp:
    """Entry point for `uvicorn fleet.agent.bootstrap:create_production_app --factory`."""
    settings = load_agent_settings()
    configure_logging(SERVICE_NAME, settings.log_level)
    return build_app(settings)
