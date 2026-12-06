"""Ports of `fleet_api` (small, defined where they are used)."""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from fleet.fleet_api.domain.values import AlertView, OperatorAccount, Principal, VehicleView


class OperatorRepository(Protocol):
    async def find_enabled_by_email(self, email: str) -> OperatorAccount | None:
        """The enabled operator with this (normalized) email, or `None`."""
        ...


class PasswordHasher(Protocol):
    async def verify(self, password_hash: str, password: str) -> bool:
        """Whether `password` matches `password_hash`."""
        ...

    async def verify_unknown(self, password: str) -> None:
        """Spend the time of a real check: an unknown email must cost as much as a bad password."""
        ...


class SessionIssuer(Protocol):
    def issue(self, principal: Principal) -> str:
        """An opaque, signed session token for `principal`."""
        ...


class FleetReadRepository(Protocol):
    async def list_vehicles(self, plate: str | None = None) -> Sequence[VehicleView]:
        """The current state of every vehicle, or only the one with this exact plate."""
        ...

    async def list_open_alerts(
        self, limit: int, severity: str | None = None
    ) -> Sequence[AlertView]:
        """Open alerts, most recent first, optionally of one severity."""
        ...

    async def list_stopped(
        self, stopped_before: datetime, zone_type: str | None
    ) -> Sequence[VehicleView]:
        """Stopped vehicles whose stop began at or before `stopped_before`, oldest stop first,
        optionally only those inside a zone of `zone_type`."""
        ...


@dataclass(frozen=True, slots=True)
class Batch:
    """What a connection should send now."""

    vehicles: list[VehicleView] = field(default_factory=list)
    alerts: list[AlertView] = field(default_factory=list)


class FeedSubscription(Protocol):
    """What one open connection reads from the live feed."""

    def poll(self) -> Batch:
        """Take what is due now: every queued alert, and the vehicles if their window closed."""
        ...

    def seconds_until_due(self) -> float | None:
        """Seconds until the vehicle batch is due (0 if due now); `None` if nothing is pending."""
        ...


class FeedSubscriptions(Protocol):
    """Opens and closes the connections of the live feed."""

    def subscribe(self, on_ready: Callable[[], None]) -> FeedSubscription:
        """Start receiving; `on_ready` is called whenever something new is queued."""
        ...

    def unsubscribe(self, subscription: FeedSubscription) -> None:
        """Stop receiving. Safe to call more than once."""
        ...


class FeedSink(Protocol):
    """Where the Kafka consumer hands the changes it reads."""

    def vehicle_changed(self, event_id: uuid.UUID, view: VehicleView) -> bool:
        """Apply a state change once. Returns False for a duplicate."""
        ...

    def alert_raised(self, alert_id: uuid.UUID, view: AlertView) -> bool:
        """Deliver an alert once. Returns False for a duplicate."""
        ...
