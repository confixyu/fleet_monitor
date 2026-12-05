"""Classification of a point against the vehicle state (stream-processing.md §5)."""

from datetime import timedelta
from enum import StrEnum

from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import EventTime, ReceivedTime


class PointClass(StrEnum):
    LATE = "late"  # not newer than the state: history only
    DEFERRED = "deferred"  # newer, but received long after it happened: state, no live alerts
    LIVE = "live"  # newer and fresh


def is_live(received_at: ReceivedTime, recorded_at: EventTime, live_threshold: timedelta) -> bool:
    """Received no later than `live_threshold` after it happened (the device clock is close)."""
    return received_at.value - recorded_at.value <= live_threshold


def classify(
    point: TelemetryPoint, last_seen_at: EventTime | None, live_threshold: timedelta
) -> PointClass:
    if last_seen_at is not None and point.recorded_at.value <= last_seen_at.value:
        return PointClass.LATE
    live = is_live(point.received_at, point.recorded_at, live_threshold)
    return PointClass.LIVE if live else PointClass.DEFERRED
