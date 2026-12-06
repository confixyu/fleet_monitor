from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from fleet.fleet_api.interfaces.http.dependencies import Deps, authenticate_operator
from fleet.fleet_api.interfaces.http.schemas import AlertOut, alert_out

# Bounds of `GET /v1/alerts` (api.md section 3): out of range is a 422 before any query.
DEFAULT_LIMIT = 100
MAX_LIMIT = 200

router = APIRouter(dependencies=[Depends(authenticate_operator)])


@router.get("/v1/alerts")
async def list_open_alerts(
    deps: Deps,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    severity: Literal["critical", "warning", "info"] | None = None,
) -> list[AlertOut]:
    return [alert_out(a) for a in await deps.list_open_alerts.execute(limit, severity)]
