"""`Depends` helpers: authenticate the device and recover what `bootstrap` already built."""

import logging
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends, Request

from fleet.ingestion.application.use_cases.accept_telemetry_batch import AcceptTelemetryBatch
from fleet.shared.logging import log_event
from fleet.shared.security import DeviceIdentity, InvalidDeviceToken

logger = logging.getLogger(__name__)

_BEARER = "bearer"


class AuthenticationFailed(Exception):  # noqa: N818 - translated to HTTP 401 by the handlers
    """The request has no valid device token."""


class TokenVerifier(Protocol):
    """What the routes need from the token checker; `DeviceTokenVerifier` satisfies it."""

    def verify(self, token: str) -> DeviceIdentity:
        """Return the identity proven by `token` or raise `InvalidDeviceToken`."""
        ...


@dataclass(frozen=True, slots=True)
class IngestionDependencies:
    """What the routes need, built by `bootstrap` and read through `app.state`."""

    accept_batch: AcceptTelemetryBatch
    token_verifier: TokenVerifier


class DependenciesNotConfigured(RuntimeError):
    """The application was built without `bootstrap` wiring its dependencies."""


def bearer_token_from(authorization: str) -> str | None:
    """The token of an `Authorization: Bearer <token>` value, or None when there is none."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != _BEARER or not token.strip():
        return None
    return token.strip()


def _dependencies(request: Request) -> IngestionDependencies:
    """The single typed access to `app.state`: fails loudly if `bootstrap` did not set it."""
    deps = getattr(request.app.state, "deps", None)
    if not isinstance(deps, IngestionDependencies):
        raise DependenciesNotConfigured(
            "ingestion dependencies are not configured: build the app through bootstrap"
        )
    return deps


def authenticate_device(request: Request) -> DeviceIdentity:
    """Verify the bearer token. The reason is logged; the token never is."""
    token = bearer_token_from(request.headers.get("authorization", ""))
    if token is None:
        log_event(logger, "auth_failed", level=logging.WARNING, reason="missing_bearer_token")
        raise AuthenticationFailed
    try:
        return _dependencies(request).token_verifier.verify(token)
    except InvalidDeviceToken as exc:
        log_event(logger, "auth_failed", level=logging.WARNING, reason=exc.reason)
        raise AuthenticationFailed from None


def get_accept_batch(request: Request) -> AcceptTelemetryBatch:
    return _dependencies(request).accept_batch


Device = Annotated[DeviceIdentity, Depends(authenticate_device)]
AcceptBatch = Annotated[AcceptTelemetryBatch, Depends(get_accept_batch)]
