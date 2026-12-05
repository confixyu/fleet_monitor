"""Builds the ASGI application: FastAPI plus the outer middleware, with dependencies injected."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.ingestion.interfaces.http.body_limit import (
    DEFAULT_BODY_READ_TIMEOUT_S,
    BodyLimitMiddleware,
)
from fleet.ingestion.interfaces.http.dependencies import IngestionDependencies
from fleet.ingestion.interfaces.http.errors import install_error_handlers
from fleet.ingestion.interfaces.http.middleware import RequestContextMiddleware
from fleet.ingestion.interfaces.http.router import router

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


@dataclass(frozen=True, slots=True)
class HttpConfig:
    max_body_bytes: int
    publish_retry_after_s: int
    body_read_timeout_s: float = DEFAULT_BODY_READ_TIMEOUT_S


def create_app(
    config: HttpConfig,
    deps: IngestionDependencies | None = None,
    lifespan: Lifespan | None = None,
) -> ASGIApp:
    """Return the full ASGI stack.

    `deps` may be given now (tests) or assigned to `app.state.deps` inside `lifespan`
    (production, once the Kafka producer is open).
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    if deps is not None:
        app.state.deps = deps
    install_error_handlers(app, config.publish_retry_after_s)
    app.include_router(router)
    # Outermost first: request context (headers, request id) wraps the body limit, which wraps
    # the app, so every response, including Starlette's own 500, is hardened.
    limited = BodyLimitMiddleware(
        app, config.max_body_bytes, config.body_read_timeout_s, require_bearer=True
    )
    return RequestContextMiddleware(limited)
