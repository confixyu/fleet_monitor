from fastapi import APIRouter
from fastapi.responses import JSONResponse

from fleet.fleet_api.interfaces.http.dependencies import Deps

router = APIRouter()


@router.get("/health")
async def health(deps: Deps) -> JSONResponse:
    """Unauthenticated, internal network. A dead feed consumer would leave the dashboard frozen."""
    if not deps.is_feed_alive():
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return JSONResponse({"status": "ok"})
