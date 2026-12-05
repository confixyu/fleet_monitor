"""Validation rules for a single point (RF-02). Pure: "now" is always a parameter."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from fleet.ingestion.domain.errors import AllPointsRejected
from fleet.ingestion.domain.points import RawPoint, RejectedPoint, RejectionReason, TelemetryPoint
from fleet.ingestion.domain.values import LAT_LIMIT, LON_LIMIT, EventTime, GeoPoint

ACCURACY_MAX_M = 10_000.0
SPEED_MAX_KMH = 300.0
HEADING_LIMIT_DEG = 360.0  # exclusive
BATTERY_MAX_PCT = 100


def _is_finite(value: float | None) -> bool:
    return value is None or math.isfinite(value)


def _within(value: float | None, low: float, high: float) -> bool:
    return value is None or low <= value <= high


@dataclass(frozen=True, slots=True)
class BatchVerdict:
    """The outcome of judging a batch point by point; `accepted` is never empty."""

    accepted: tuple[TelemetryPoint, ...]
    rejected: tuple[RejectedPoint, ...]


@dataclass(frozen=True, slots=True)
class PointValidationPolicy:
    """Ranges, future tolerance and offline window, in that order of precedence."""

    future_tolerance: timedelta
    max_age: timedelta

    def judge(self, points: Sequence[RawPoint], now: datetime) -> BatchVerdict:
        """Split a batch into accepted and rejected points (RF-02).

        Raises `AllPointsRejected` when no point survives: a batch that carries nothing valid
        is an error, not an empty success.
        """
        accepted: list[TelemetryPoint] = []
        rejected: list[RejectedPoint] = []
        for raw in points:
            outcome = self.validate(raw, now)
            if isinstance(outcome, RejectedPoint):
                rejected.append(outcome)
            else:
                accepted.append(outcome)
        if not accepted:
            raise AllPointsRejected(rejected)
        return BatchVerdict(accepted=tuple(accepted), rejected=tuple(rejected))

    def validate(self, raw: RawPoint, now: datetime) -> TelemetryPoint | RejectedPoint:
        reason = self._format_problem(raw) or self._range_problem(raw)
        if reason is None:
            reason = self._time_problem(raw.recorded_at, now)
        if reason is not None:
            return RejectedPoint(event_id=raw.event_id, reason=reason)
        return TelemetryPoint(
            event_id=raw.event_id,
            recorded_at=EventTime(raw.recorded_at),
            position=GeoPoint(raw.lat, raw.lon),
            accuracy_m=raw.accuracy_m,
            speed_kmh=raw.speed_kmh,
            heading_deg=raw.heading_deg,
            battery_pct=raw.battery_pct,
        )

    @staticmethod
    def _format_problem(raw: RawPoint) -> RejectionReason | None:
        numbers = (raw.lat, raw.lon, raw.accuracy_m, raw.speed_kmh, raw.heading_deg)
        aware = raw.recorded_at.tzinfo is not None and raw.recorded_at.utcoffset() is not None
        if aware and all(_is_finite(n) for n in numbers):
            return None
        return RejectionReason.INVALID_FORMAT

    @staticmethod
    def _range_problem(raw: RawPoint) -> RejectionReason | None:
        in_range = (
            _within(raw.lat, -LAT_LIMIT, LAT_LIMIT)
            and _within(raw.lon, -LON_LIMIT, LON_LIMIT)
            and _within(raw.accuracy_m, 0.0, ACCURACY_MAX_M)
            and _within(raw.speed_kmh, 0.0, SPEED_MAX_KMH)
            and (raw.heading_deg is None or 0.0 <= raw.heading_deg < HEADING_LIMIT_DEG)
            and _within(raw.battery_pct, 0, BATTERY_MAX_PCT)
        )
        return None if in_range else RejectionReason.OUT_OF_RANGE

    def _time_problem(self, recorded_at: datetime, now: datetime) -> RejectionReason | None:
        if recorded_at > now + self.future_tolerance:
            return RejectionReason.FUTURE_TIMESTAMP
        if recorded_at < now - self.max_age:
            return RejectionReason.TOO_OLD
        return None
