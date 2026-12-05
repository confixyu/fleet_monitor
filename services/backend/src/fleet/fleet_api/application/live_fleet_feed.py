"""Fan-out of the live fleet to the open SSE connections (RF-21, RF-22, RNF-02).

Pure and clock-driven: it never sleeps, waits or reads a socket, and it has no event loop. The
Kafka consumer calls `vehicle_changed` / `alert_raised`; each connection owns a `Subscription`,
is told through its `on_ready` callback that something was queued, and asks what is due. How to
sleep until then is the transport's business (`interfaces`); the instants come from the one
injected `Clock`.

- Vehicles: each connection keeps only the latest state per vehicle, and a batch leaves once the
  window (1 s) opened by the first pending change has elapsed. At 1.000 changes/s over 5.000
  vehicles that is one message per second with at most 5.000 vehicles, whatever the rate (AUD-001).
- Alerts leave at once. The queue of a slow connection is bounded and drops its oldest alerts:
  the `snapshot` of the next connection recovers them. Vehicle states cannot pile up at all.
- Duplicates (at-least-once delivery) are dropped by a bounded LRU of the last ids seen.
"""

import uuid
from collections import OrderedDict, deque
from collections.abc import Callable

from fleet.fleet_api.application.ports import Batch, FeedSubscription
from fleet.fleet_api.domain.values import AlertView, VehicleView
from fleet.shared.clock import Clock


class _SeenIds:
    """Bounded set of ids: when full, the least recently seen one is forgotten."""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._ids: OrderedDict[uuid.UUID, None] = OrderedDict()

    def add(self, item: uuid.UUID) -> bool:
        """True if `item` is new; False if it was already there."""
        if item in self._ids:
            self._ids.move_to_end(item)
            return False
        self._ids[item] = None
        if len(self._ids) > self._capacity:
            self._ids.popitem(last=False)
        return True


class Subscription:
    """The pending output of one connection."""

    def __init__(
        self, clock: Clock, window_s: float, max_alerts: int, on_ready: Callable[[], None]
    ) -> None:
        self._clock = clock
        self._on_ready = on_ready
        self._window_s = window_s
        self._pending: dict[uuid.UUID, VehicleView] = {}
        self._window_opened_at: float | None = None
        self._alerts: deque[AlertView] = deque(maxlen=max_alerts)

    def _now_s(self) -> float:
        return self._clock.now().timestamp()

    def push_vehicle(self, view: VehicleView) -> None:
        current = self._pending.get(view.vehicle_id)
        if current is not None and current.last_seen_at > view.last_seen_at:
            return  # an older state never replaces a newer one
        if not self._pending:
            self._window_opened_at = self._now_s()
        self._pending[view.vehicle_id] = view
        self._on_ready()

    def push_alert(self, view: AlertView) -> None:
        self._alerts.append(view)
        self._on_ready()

    def seconds_until_due(self) -> float | None:
        """Seconds until the vehicle batch is due (0 if due now); None if nothing is pending."""
        if self._window_opened_at is None:
            return None
        return max(self._window_opened_at + self._window_s - self._now_s(), 0.0)

    def poll(self) -> Batch:
        """Take what is due now: every queued alert, and the vehicles if their window closed."""
        alerts = list(self._alerts)
        self._alerts.clear()
        vehicles: list[VehicleView] = []
        if self._pending and self.seconds_until_due() == 0.0:
            vehicles = list(self._pending.values())
            self._pending.clear()
            self._window_opened_at = None
        return Batch(vehicles, alerts)


class LiveFleetFeed:
    def __init__(self, clock: Clock, window_s: float, remembered_ids: int, max_alerts: int) -> None:
        self._clock = clock
        self._window_s = window_s
        self._max_alerts = max_alerts
        # Two sets, so a vehicle event id can never hide an alert id.
        self._seen_events = _SeenIds(remembered_ids)
        self._seen_alerts = _SeenIds(remembered_ids)
        self._subscriptions: set[Subscription] = set()

    def subscribe(self, on_ready: Callable[[], None] = lambda: None) -> Subscription:
        subscription = Subscription(self._clock, self._window_s, self._max_alerts, on_ready)
        self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: FeedSubscription) -> None:
        if isinstance(subscription, Subscription):  # idempotent: unknown ones are ignored
            self._subscriptions.discard(subscription)

    def subscriber_count(self) -> int:
        return len(self._subscriptions)

    def vehicle_changed(self, event_id: uuid.UUID, view: VehicleView) -> bool:
        """Apply a state change once. Returns False for a duplicate."""
        if not self._seen_events.add(event_id):
            return False
        for subscription in self._subscriptions:
            subscription.push_vehicle(view)
        return True

    def alert_raised(self, alert_id: uuid.UUID, view: AlertView) -> bool:
        """Deliver an alert once. Returns False for a duplicate."""
        if not self._seen_alerts.add(alert_id):
            return False
        for subscription in self._subscriptions:
            subscription.push_alert(view)
        return True
