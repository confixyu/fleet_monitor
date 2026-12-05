"""`Depends` helpers: authenticate the operator and recover what `bootstrap` already built."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from fleet.fleet_api.application.ports import FeedSubscriptions
from fleet.fleet_api.application.use_cases.list_open_alerts import ListOpenAlerts
from fleet.fleet_api.application.use_cases.list_vehicles import ListVehicles
from fleet.fleet_api.application.use_cases.login import Login
from fleet.fleet_api.domain.values import OperatorId, Principal
from fleet.fleet_api.interfaces.http.errors import AuthenticationFailed, ProblemError
from fleet.fleet_api.interfaces.http.ports import LoginLimiter, SessionVerifier
from fleet.fleet_api.interfaces.http.problems import FORBIDDEN, TOO_MANY_REQUESTS
from fleet.shared.clock import Clock
from fleet.shared.logging import log_event
from fleet.shared.security import InvalidSessionToken, VerifiedSession

logger = logging.getLogger(__name__)

SESSION_COOKIE = "session"
FORWARDED_FOR_HEADER = "x-forwarded-for"
UNKNOWN_CLIENT = "unknown"


@dataclass(frozen=True, slots=True)
class HttpConfig:
    max_body_bytes: int
    allowed_origin: str
    session_max_age_s: int
    heartbeat_s: float
    snapshot_alerts: int
    # Only behind the dashboard's nginx, which sets the header: a direct client could forge it.
    trust_forwarded_for: bool = False


@dataclass(frozen=True, slots=True)
class FleetApiDependencies:
    """What the routes need, built by `bootstrap` and read through `app.state`."""

    login: Login
    list_vehicles: ListVehicles
    list_open_alerts: ListOpenAlerts
    feed: FeedSubscriptions
    session_verifier: SessionVerifier
    login_limiter: LoginLimiter
    clock: Clock
    is_feed_alive: Callable[[], bool]


class DependenciesNotConfigured(RuntimeError):
    """The application was built without `bootstrap` wiring its dependencies."""


def deps_of(request: Request) -> FleetApiDependencies:
    """The single typed access to `app.state`: fails loudly if `bootstrap` did not set it."""
    deps = getattr(request.app.state, "deps", None)
    if not isinstance(deps, FleetApiDependencies):
        raise DependenciesNotConfigured(
            "fleet_api dependencies are not configured: build the app through bootstrap"
        )
    return deps


def config_of(request: Request) -> HttpConfig:
    config = getattr(request.app.state, "config", None)
    if not isinstance(config, HttpConfig):
        raise DependenciesNotConfigured("fleet_api HTTP config is not set")
    return config


def authenticate_session(request: Request) -> VerifiedSession:
    """Verify the session cookie. The reason is logged; the token never is."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        log_event(logger, "auth_failed", level=logging.WARNING, reason="missing_session")
        raise AuthenticationFailed
    try:
        return deps_of(request).session_verifier.verify(token)
    except InvalidSessionToken as exc:
        log_event(logger, "auth_failed", level=logging.WARNING, reason=exc.reason)
        raise AuthenticationFailed from None


def authenticate_operator(
    session: Annotated[VerifiedSession, Depends(authenticate_session)],
) -> Principal:
    identity = session.identity
    return Principal(OperatorId(identity.operator_id), identity.email, identity.role)


def require_allowed_origin(request: Request) -> None:
    """Login and logout change state: only the dashboard's exact origin may send them (B7)."""
    origin = request.headers.get("origin")
    if origin != config_of(request).allowed_origin:
        log_event(logger, "origin_rejected", level=logging.WARNING, present=origin is not None)
        raise ProblemError(FORBIDDEN)


def client_address(request: Request) -> str:
    """The client's IP: the one nginx appended when behind it, the socket peer otherwise."""
    if config_of(request).trust_forwarded_for:
        forwarded = request.headers.get(FORWARDED_FOR_HEADER, "")
        last_hop = forwarded.rsplit(",", 1)[-1].strip()
        if last_hop:
            return last_hop
    return request.client.host if request.client else UNKNOWN_CLIENT


def enforce_login_limit(request: Request) -> None:
    limiter = deps_of(request).login_limiter
    if not limiter.allow(client_address(request)):
        log_event(logger, "login_rate_limited", level=logging.WARNING)
        raise ProblemError(TOO_MANY_REQUESTS, {"Retry-After": str(limiter.retry_after_s)})


Session = Annotated[VerifiedSession, Depends(authenticate_session)]
OperatorSession = Annotated[Principal, Depends(authenticate_operator)]
Deps = Annotated[FleetApiDependencies, Depends(deps_of)]
Config = Annotated[HttpConfig, Depends(config_of)]
