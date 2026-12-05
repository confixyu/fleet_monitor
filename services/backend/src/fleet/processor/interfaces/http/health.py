"""The only HTTP surface of the processor: `GET /health`, unauthenticated, internal network."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse


@dataclass(frozen=True, slots=True)
class WorkerFailureWatch:
    """How many cycles in a row each periodic loop has failed, and when that counts as failing."""

    threshold: int
    counts: Mapping[str, Callable[[], int]] = field(default_factory=dict)


def create_health_app(
    is_consuming: Callable[[], bool],
    paused_partitions: Callable[[], Sequence[str]],
    failure_watch: WorkerFailureWatch,
    background_tasks: Mapping[str, Callable[[], bool]] | None = None,
    quarantined_outbox_rows: Callable[[], int] | None = None,
) -> FastAPI:
    """Both callables are supplied by `bootstrap`.

    `is_consuming` tells whether the consumer loop is still alive; `background_tasks` does the
    same for the others (the outbox relay and the sweeper), by name. `paused_partitions` lists the
    partitions held back because of a message or a batch the processor cannot store: while there
    is any the service is degraded, because Kafka retention would eventually delete what waits
    behind it.

    `failure_watch` gives, by name, how many cycles in a row each periodic loop has failed.
    Their errors never end the loop, so this is how a loop that fails every cycle is noticed:
    from its threshold on, `/health` is degraded and names it. A good cycle resets the count.

    `quarantined_outbox_rows` is how many events the broker refused for good and the relay set
    aside: nothing retries them, a person has to look, so while there are any the service is
    degraded and reports the number.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    workers = {"consumer": is_consuming, **(background_tasks or {})}

    @app.get("/health")
    async def health() -> JSONResponse:
        if not all(alive() for alive in workers.values()):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        degraded: dict[str, Any] = {}
        if paused := list(paused_partitions()):
            degraded["paused_partitions"] = paused
        if failing := [
            name
            for name, count in failure_watch.counts.items()
            if count() >= failure_watch.threshold
        ]:
            degraded["failing_workers"] = failing
        if quarantined_outbox_rows is not None and (quarantined := quarantined_outbox_rows()):
            degraded["quarantined_outbox_rows"] = quarantined
        if degraded:
            return JSONResponse({"status": "degraded", **degraded}, status_code=503)
        return JSONResponse({"status": "ok"})

    return app
