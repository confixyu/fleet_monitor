"""Server-Sent Events: the wire format and the loop that serves one connection (ADR-006)."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel

from fleet.fleet_api.application.ports import Batch, FeedSubscription, FeedSubscriptions
from fleet.fleet_api.domain.values import AlertView, VehicleView
from fleet.fleet_api.interfaces.http.schemas import (
    HeartbeatOut,
    SnapshotOut,
    VehiclesUpdatedOut,
    alert_out,
    vehicle_out,
)
from fleet.shared.clock import Clock

SNAPSHOT = "snapshot"
VEHICLES_UPDATED = "vehicles.updated"
ALERT_CREATED = "alert.created"
HEARTBEAT = "heartbeat"


def format_event(event: str, payload: BaseModel, event_id: str | None = None) -> bytes:
    """One SSE event. The JSON is a single line (newlines are escaped), so `data:` is one field."""
    lines = [f"event: {event}"]
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {payload.model_dump_json()}")
    return ("\n".join(lines) + "\n\n").encode()


def snapshot_event(vehicles: Sequence[VehicleView], alerts: Sequence[AlertView]) -> bytes:
    payload = SnapshotOut(
        vehicles=[vehicle_out(v) for v in vehicles], open_alerts=[alert_out(a) for a in alerts]
    )
    return format_event(SNAPSHOT, payload)


class Wakeup:
    """Lets the connection sleep until the feed says something was queued (or a timeout)."""

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def set(self) -> None:
        self._event.set()

    async def wait(self, timeout_s: float) -> None:
        try:
            await asyncio.wait_for(self._event.wait(), max(timeout_s, 0.0))
        except TimeoutError:
            return
        finally:
            self._event.clear()


@dataclass(frozen=True, slots=True)
class StreamLimits:
    """When a connection must end, and how often it must speak. One clock for all of it."""

    clock: Clock
    heartbeat_s: float
    expires_at: datetime  # the session `exp`: an open stream never outlives its session
    is_alive: Callable[[], bool]  # False when the feed consumer died: the data would be frozen

    def now_s(self) -> float:
        return self.clock.now().timestamp()

    def is_open(self) -> bool:
        return self.is_alive() and self.now_s() < self.expires_at.timestamp()


def _events_of(batch: Batch) -> list[bytes]:
    events = []
    if batch.vehicles:
        payload = VehiclesUpdatedOut(vehicles=[vehicle_out(v) for v in batch.vehicles])
        events.append(format_event(VEHICLES_UPDATED, payload))
    for alert in batch.alerts:
        events.append(format_event(ALERT_CREATED, alert_out(alert), event_id=str(alert.id)))
    return events


async def serve_connection(
    subscription: FeedSubscription,
    wakeup: Wakeup,
    snapshot: bytes,
    limits: StreamLimits,
    feed: FeedSubscriptions,
) -> AsyncIterator[bytes]:
    """The snapshot, then what the feed hands over, then a heartbeat whenever it is quiet.

    Ends when the session expires or the feed consumer dies (the client then reconnects), and
    always leaves the feed, whether it ends, fails or is cancelled.
    """
    try:
        yield snapshot
        heartbeat_due = limits.now_s() + limits.heartbeat_s
        while limits.is_open():
            events = _events_of(subscription.poll())
            for event in events:
                yield event
            now = limits.now_s()
            if events:
                heartbeat_due = now + limits.heartbeat_s
            elif now >= heartbeat_due:
                yield format_event(HEARTBEAT, HeartbeatOut(ts=limits.clock.now()))
                heartbeat_due = now + limits.heartbeat_s
            else:
                due = subscription.seconds_until_due()
                until_expiry = limits.expires_at.timestamp() - now
                waits = [heartbeat_due - now, until_expiry] + ([] if due is None else [due])
                await wakeup.wait(min(waits))
    finally:
        feed.unsubscribe(subscription)
