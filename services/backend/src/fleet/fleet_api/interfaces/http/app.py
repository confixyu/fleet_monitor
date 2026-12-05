"""Builds the ASGI application: FastAPI plus the outer middleware, with dependencies injected."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.fleet_api.interfaces.http.body_limit import BodyLimitMiddleware
from fleet.fleet_api.interfaces.http.dependencies import FleetApiDependencies, HttpConfig
from fleet.fleet_api.interfaces.http.errors import install_error_handlers
from fleet.fleet_api.interfaces.http.routes import alerts, auth, health, stream, vehicles
from fleet.shared.request_context import RequestContextMiddleware

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    config: HttpConfig,
    deps: FleetApiDependencies | None = None,
    lifespan: Lifespan | None = None,
) -> ASGIApp:
    """Return the full ASGI stack.

    `deps` may be given now (tests) or assigned to `app.state.deps` inside `lifespan`
    (production, once the pool and the consumer are open). No CORS middleware is installed:
    the dashboard is served from the same origin, so no cross-origin response header is ever
    sent (B7).
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.config = config
    if deps is not None:
        app.state.deps = deps
    install_error_handlers(app)
    for module in (health, auth, vehicles, alerts, stream):
        app.include_router(module.router)
    # Outermost first: request context (headers, request id) wraps the body limit, which wraps
    # the app, so every response, including Starlette's own 500, is hardened.
    return RequestContextMiddleware(BodyLimitMiddleware(app, config.max_body_bytes))
