"""`GET /v1/stream`: the SSE connection of one operator."""

from fastapi import APIRouter, Depends
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from fleet.fleet_api.interfaces.http.dependencies import (
    Config,
    Deps,
    Session,
    authenticate_operator,
)
from fleet.fleet_api.interfaces.http.errors import ProblemError
from fleet.fleet_api.interfaces.http.problems import FEED_UNAVAILABLE
from fleet.fleet_api.interfaces.http.sse import (
    StreamLimits,
    Wakeup,
    serve_connection,
    snapshot_event,
)

router = APIRouter(dependencies=[Depends(authenticate_operator)])

_STREAM_HEADERS = {"X-Accel-Buffering": "no"}  # nginx must not buffer the stream


@router.get("/v1/stream")
async def stream(deps: Deps, config: Config, session: Session) -> StreamingResponse:
    if not deps.is_feed_alive():
        # Frozen data must not look live: the client reconnects until the consumer is back.
        raise ProblemError(FEED_UNAVAILABLE)
    # Subscribe first, then read the snapshot: a change in between is queued, not lost.
    wakeup = Wakeup()
    subscription = deps.feed.subscribe(wakeup.set)
    try:
        vehicles = await deps.list_vehicles.execute()
        alerts = await deps.list_open_alerts.execute(config.snapshot_alerts)
        snapshot = snapshot_event(vehicles, alerts)
    except BaseException:
        deps.feed.unsubscribe(subscription)
        raise
    limits = StreamLimits(deps.clock, config.heartbeat_s, session.expires_at, deps.is_feed_alive)
    return StreamingResponse(
        serve_connection(subscription, wakeup, snapshot, limits, deps.feed),
        media_type="text/event-stream",
        headers=_STREAM_HEADERS,
        # Also leaves the feed if the response ends before the generator ever started; the
        # generator's own `finally` covers cancellation. `unsubscribe` is idempotent.
        background=BackgroundTask(deps.feed.unsubscribe, subscription),
    )
