"""Ports of the ingestion use cases (defined by the consumer, small by design)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from fleet.ingestion.domain.points import AcceptedTelemetryPoint


class EventPublisher(Protocol):
    async def publish_many(self, points: Sequence[AcceptedTelemetryPoint]) -> None:
        """Publish every point or raise `PublishUnavailable`; returns once the bus confirmed."""
        ...


class Clock(Protocol):
    def now(self) -> datetime:
        """Current instant, timezone-aware (UTC)."""
        ...
