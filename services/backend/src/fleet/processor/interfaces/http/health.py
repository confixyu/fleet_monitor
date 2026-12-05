"""The only HTTP surface of the processor: `GET /health`, unauthenticated, internal network."""

from collections.abc import Callable, Sequence

from fastapi import FastAPI
from fastapi.responses import JSONResponse


def create_health_app(
    is_consuming: Callable[[], bool], paused_partitions: Callable[[], Sequence[str]]
) -> FastAPI:
    """Both callables are supplied by `bootstrap`.

    `is_consuming` tells whether the consumer loop is still alive. `paused_partitions` lists the
    partitions held back because of a message or a batch the processor cannot store: while there
    is any the service is degraded, because Kafka retention would eventually delete what waits
    behind it.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> JSONResponse:
        if not is_consuming():
            return JSONResponse({"status": "unavailable"}, status_code=503)
        paused = list(paused_partitions())
        if paused:
            return JSONResponse(
                {"status": "degraded", "paused_partitions": paused}, status_code=503
            )
        return JSONResponse({"status": "ok"})

    return app
