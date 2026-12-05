"""Exception handlers: every error leaves as `application/problem+json` without internals."""

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from fleet.fleet_api.domain.errors import InvalidCredentials
from fleet.fleet_api.interfaces.http.problems import (
    INTERNAL_ERROR,
    INVALID_CREDENTIALS,
    INVALID_REQUEST,
    UNAUTHORIZED,
)
from fleet.shared.logging import current_request_id, log_event
from fleet.shared.problem import PROBLEM_CONTENT_TYPE, Problem

logger = logging.getLogger(__name__)


class ProblemError(Exception):
    """Raised inside `interfaces` to answer with a given problem."""

    def __init__(self, problem: Problem, headers: dict[str, str] | None = None) -> None:
        super().__init__(problem.slug)
        self.problem = problem
        self.headers = headers


class AuthenticationFailed(Exception):  # noqa: N818 - translated to HTTP 401 by the handlers
    """The request has no valid operator session."""


def problem_response(problem: Problem, headers: dict[str, str] | None = None) -> Response:
    return Response(
        content=problem.body(current_request_id()),
        status_code=problem.status,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    async def on_problem(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, ProblemError)  # noqa: S101 - narrows the type for mypy
        return problem_response(exc.problem, exc.headers)

    async def on_unauthorized(_: Request, __: Exception) -> Response:
        return problem_response(UNAUTHORIZED)

    async def on_invalid_credentials(_: Request, __: Exception) -> Response:
        return problem_response(INVALID_CREDENTIALS)

    async def on_validation(_: Request, __: Exception) -> Response:
        # Never echo what was sent: it may be a password.
        return problem_response(INVALID_REQUEST)

    async def on_http_exception(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, StarletteHTTPException)  # noqa: S101
        phrase = HTTPStatus(exc.status_code).phrase
        problem = Problem(phrase.lower().replace(" ", "-"), phrase, exc.status_code)
        return problem_response(problem, headers=dict(exc.headers or {}))

    async def on_unexpected(_: Request, exc: Exception) -> Response:
        # Detail goes to the log only; the client gets a generic body with the request id.
        log_event(logger, "unhandled_error", level=logging.ERROR, error_type=type(exc).__name__)
        return problem_response(INTERNAL_ERROR)

    app.add_exception_handler(ProblemError, on_problem)
    app.add_exception_handler(AuthenticationFailed, on_unauthorized)
    app.add_exception_handler(InvalidCredentials, on_invalid_credentials)
    app.add_exception_handler(RequestValidationError, on_validation)
    app.add_exception_handler(StarletteHTTPException, on_http_exception)
    app.add_exception_handler(Exception, on_unexpected)
