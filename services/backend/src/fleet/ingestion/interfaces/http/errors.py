"""Exception handlers: every error leaves as `application/problem+json` without internals."""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from fleet.ingestion.domain.errors import AllPointsRejected, PublishUnavailable
from fleet.ingestion.interfaces.http.dependencies import AuthenticationFailed
from fleet.ingestion.interfaces.http.problem import (
    ALL_POINTS_REJECTED,
    BROKER_UNAVAILABLE,
    INTERNAL_ERROR,
    INVALID_BATCH,
    UNAUTHORIZED,
)
from fleet.shared.logging import current_request_id, log_event
from fleet.shared.problem import PROBLEM_CONTENT_TYPE, Problem

logger = logging.getLogger(__name__)


class ProblemError(Exception):
    """Raised inside `interfaces` to answer with a given problem."""

    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.slug)
        self.problem = problem


def problem_response(
    problem: Problem,
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> Response:
    return Response(
        content=problem.body(current_request_id(), extra),
        status_code=problem.status,
        media_type=PROBLEM_CONTENT_TYPE,
        headers=headers,
    )


def install_error_handlers(app: FastAPI, retry_after_s: int) -> None:
    async def on_problem(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, ProblemError)  # noqa: S101 - narrows the type for mypy
        return problem_response(exc.problem)

    async def on_unauthorized(_: Request, __: Exception) -> Response:
        return problem_response(UNAUTHORIZED, headers={"WWW-Authenticate": "Bearer"})

    async def on_all_rejected(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, AllPointsRejected)  # noqa: S101
        rejected = [{"event_id": str(r.event_id), "reason": r.reason.value} for r in exc.rejected]
        log_event(logger, "batch_rejected", level=logging.INFO, rejected=len(rejected))
        return problem_response(ALL_POINTS_REJECTED, extra={"rejected": rejected})

    async def on_publish_unavailable(_: Request, __: Exception) -> Response:
        log_event(logger, "publish_unavailable", level=logging.ERROR)
        return problem_response(BROKER_UNAVAILABLE, headers={"Retry-After": str(retry_after_s)})

    async def on_validation(_: Request, __: Exception) -> Response:
        return problem_response(INVALID_BATCH)

    async def on_http_exception(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, StarletteHTTPException)  # noqa: S101
        phrase = HTTPStatus(exc.status_code).phrase
        problem = Problem(phrase.lower().replace(" ", "-"), phrase, exc.status_code)
        return problem_response(problem, headers=dict(exc.headers or {}))

    async def on_unexpected(_: Request, exc: Exception) -> Response:
        # Detail goes to the log only; the client gets a generic body with the request id.
        log_event(
            logger,
            "unhandled_error",
            level=logging.ERROR,
            error_type=type(exc).__name__,
        )
        return problem_response(INTERNAL_ERROR)

    app.add_exception_handler(ProblemError, on_problem)
    app.add_exception_handler(AuthenticationFailed, on_unauthorized)
    app.add_exception_handler(AllPointsRejected, on_all_rejected)
    app.add_exception_handler(PublishUnavailable, on_publish_unavailable)
    app.add_exception_handler(RequestValidationError, on_validation)
    app.add_exception_handler(StarletteHTTPException, on_http_exception)
    app.add_exception_handler(Exception, on_unexpected)
