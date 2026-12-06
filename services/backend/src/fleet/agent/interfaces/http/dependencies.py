"""`Depends` helpers: authenticate the operator and recover what `bootstrap` already built."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends, Request

from fleet.agent.application.use_cases import AnswerFleetQuestion
from fleet.agent.domain import OperatorSession
from fleet.agent.interfaces.http.errors import AuthenticationFailed, ProblemError
from fleet.agent.interfaces.http.problems import FORBIDDEN
from fleet.shared.logging import log_event
from fleet.shared.security import InvalidSessionToken, VerifiedSession

logger = logging.getLogger(__name__)

SESSION_COOKIE = "session"


class SessionVerifier(Protocol):
    def verify(self, token: str) -> VerifiedSession:
        """The session proven by `token`; raises `InvalidSessionToken` otherwise."""
        ...


@dataclass(frozen=True, slots=True)
class HttpConfig:
    max_body_bytes: int
    allowed_origin: str


@dataclass(frozen=True, slots=True)
class AgentDependencies:
    """What the routes need, built by `bootstrap` and read through `app.state`."""

    answer: AnswerFleetQuestion
    session_verifier: SessionVerifier
    # Component name -> "ok" or what is wrong with it; any other value makes `/health` degraded.
    components: Callable[[], Mapping[str, str]]


class DependenciesNotConfigured(RuntimeError):
    """The application was built without `bootstrap` wiring its dependencies."""


def deps_of(request: Request) -> AgentDependencies:
    deps = getattr(request.app.state, "deps", None)
    if not isinstance(deps, AgentDependencies):
        raise DependenciesNotConfigured("agent dependencies are not configured: use bootstrap")
    return deps


def config_of(request: Request) -> HttpConfig:
    config = getattr(request.app.state, "config", None)
    if not isinstance(config, HttpConfig):
        raise DependenciesNotConfigured("agent HTTP config is not set")
    return config


def require_allowed_origin(request: Request) -> None:
    """A question costs money and reads fleet data: only the dashboard's exact origin may ask."""
    origin = request.headers.get("origin")
    if origin != config_of(request).allowed_origin:
        log_event(logger, "origin_rejected", level=logging.WARNING, present=origin is not None)
        raise ProblemError(FORBIDDEN)


def authenticate_operator(request: Request) -> OperatorSession:
    """Verify the session cookie; the reason is logged, the token never is."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        log_event(logger, "auth_failed", level=logging.WARNING, reason="missing_session")
        raise AuthenticationFailed
    try:
        session = deps_of(request).session_verifier.verify(token)
    except InvalidSessionToken as exc:
        log_event(logger, "auth_failed", level=logging.WARNING, reason=exc.reason)
        raise AuthenticationFailed from None
    return OperatorSession(str(session.identity.operator_id), token)


Operator = Annotated[OperatorSession, Depends(authenticate_operator)]
Deps = Annotated[AgentDependencies, Depends(deps_of)]
