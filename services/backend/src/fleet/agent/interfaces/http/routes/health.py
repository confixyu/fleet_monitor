from fastapi import APIRouter
from fastapi.responses import JSONResponse

from fleet.agent.interfaces.http.dependencies import Deps

router = APIRouter()

OK = "ok"


@router.get("/health")
async def health(deps: Deps) -> JSONResponse:
    """Unauthenticated, internal network. Degraded is still alive: the rest of the system works."""
    components = dict(deps.components())
    degraded = any(state != OK for state in components.values())
    return JSONResponse({"status": "degraded" if degraded else OK, "components": components})
