"""In-memory `EventPublisher` for tests."""

from collections.abc import Sequence

from fleet.ingestion.domain.errors import PublishUnavailable
from fleet.ingestion.domain.points import AcceptedTelemetryPoint


class RecordingEventPublisher:
    """Records published points; can be told to fail like an unreachable broker."""

    def __init__(self, *, fail: bool = False) -> None:
        self.published: list[AcceptedTelemetryPoint] = []
        self.calls = 0
        self._fail = fail

    async def publish_many(self, points: Sequence[AcceptedTelemetryPoint]) -> None:
        self.calls += 1
        if self._fail:
            raise PublishUnavailable("broker did not confirm")
        self.published.extend(points)
