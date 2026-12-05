"""Login, logout and the current operator. They translate; the rules live in `Login`."""

import logging

from fastapi import APIRouter, Depends, Request, Response
from pydantic import ValidationError

from fleet.fleet_api.interfaces.http.dependencies import (
    SESSION_COOKIE,
    Config,
    Deps,
    OperatorSession,
    authenticate_operator,
    enforce_login_limit,
    require_allowed_origin,
)
from fleet.fleet_api.interfaces.http.errors import ProblemError
from fleet.fleet_api.interfaces.http.problems import INVALID_REQUEST
from fleet.fleet_api.interfaces.http.schemas import LoginIn, MeOut, me_out
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/v1/auth/login",
    status_code=204,
    dependencies=[Depends(require_allowed_origin), Depends(enforce_login_limit)],
)
async def login(request: Request, deps: Deps, config: Config) -> Response:
    try:
        credentials = LoginIn.model_validate_json(await request.body())
    except ValidationError:
        raise ProblemError(INVALID_REQUEST) from None
    session = await deps.login.execute(credentials.email, credentials.password)
    log_event(logger, "login_succeeded", operator_id=str(session.principal.operator_id.value))
    response = Response(status_code=204)
    response.set_cookie(
        SESSION_COOKIE,
        session.token,
        max_age=config.session_max_age_s,
        path="/",
        httponly=True,
        secure=True,
        samesite="strict",
    )
    return response


@router.post(
    "/v1/auth/logout",
    status_code=204,
    dependencies=[Depends(require_allowed_origin), Depends(authenticate_operator)],
)
async def logout() -> Response:
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=True, samesite="strict")
    return response


@router.get("/v1/auth/me")
async def me(principal: OperatorSession) -> MeOut:
    return me_out(principal)
