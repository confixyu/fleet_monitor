"""Builds the ASGI application: FastAPI plus the outer middleware, with dependencies injected."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.agent.interfaces.http.body_limit import BodyLimitMiddleware
from fleet.agent.interfaces.http.dependencies import AgentDependencies, HttpConfig
from fleet.agent.interfaces.http.errors import install_error_handlers
from fleet.agent.interfaces.http.routes import chat, health
from fleet.shared.request_context import RequestContextMiddleware

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    config: HttpConfig,
    deps: AgentDependencies | None = None,
    lifespan: Lifespan | None = None,
) -> ASGIApp:
    """Return the full ASGI stack.

    `deps` may be given now (tests) or assigned to `app.state.deps` inside `lifespan`. No CORS
    middleware is installed: the dashboard reaches the agent through its own origin (nginx), so
    no cross-origin response header is ever sent.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.config = config
    if deps is not None:
        app.state.deps = deps
    install_error_handlers(app)
    for module in (health, chat):
        app.include_router(module.router)
    # Outermost first: request context (headers, request id) wraps the body limit, which wraps
    # the app, so every response, including Starlette's own 500, is hardened.
    return RequestContextMiddleware(BodyLimitMiddleware(app, config.max_body_bytes))
