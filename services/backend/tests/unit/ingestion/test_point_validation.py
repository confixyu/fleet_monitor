"""PointValidationPolicy: exact boundaries of every rule (control B3)."""

import math
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from fleet.ingestion.domain.errors import AllPointsRejected
from fleet.ingestion.domain.points import RawPoint, RejectedPoint, RejectionReason, TelemetryPoint
from fleet.ingestion.domain.validation import PointValidationPolicy

NOW = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
EVENT_ID = uuid.UUID("0193a6c2-6f00-7a01-8b2c-3d4e5f607182")
POLICY = PointValidationPolicy(future_tolerance=timedelta(minutes=5), max_age=timedelta(hours=24))


def _raw(**overrides: object) -> RawPoint:
    values: dict[str, object] = {
        "event_id": EVENT_ID,
        "recorded_at": NOW,
        "lat": 4.6533,
        "lon": -74.0836,
        "accuracy_m": 8.5,
        "speed_kmh": 0.4,
        "heading_deg": 182.0,
        "battery_pct": 76,
    }
    values.update(overrides)
    return RawPoint(**values)  # type: ignore[arg-type]


def _reason(raw: RawPoint) -> RejectionReason | None:
    result = POLICY.validate(raw, NOW)
    return result.reason if isinstance(result, RejectedPoint) else None


@pytest.mark.unit
def test_valid_point_is_accepted_with_utc_event_time() -> None:
    bogota = timezone(timedelta(hours=-5))
    result = POLICY.validate(_raw(recorded_at=NOW.astimezone(bogota)), NOW)

    assert isinstance(result, TelemetryPoint)
    assert result.event_id == EVENT_ID
    assert result.recorded_at.value == NOW
    assert result.recorded_at.value.utcoffset() == timedelta(0)
    assert (result.position.lat, result.position.lon) == (4.6533, -74.0836)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lat", 90.0),
        ("lat", -90.0),
        ("lon", 180.0),
        ("lon", -180.0),
        ("accuracy_m", 0.0),
        ("accuracy_m", 10000.0),
        ("speed_kmh", 0.0),
        ("speed_kmh", 300.0),
        ("heading_deg", 0.0),
        ("heading_deg", 359.999),
        ("battery_pct", 0),
        ("battery_pct", 100),
    ],
)
def test_values_exactly_on_the_limit_are_accepted(field: str, value: float) -> None:
    assert _reason(_raw(**{field: value})) is None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lat", 90.0001),
        ("lat", -90.0001),
        ("lat", 91),
        ("lon", 180.0001),
        ("lon", -180.0001),
        ("accuracy_m", -0.1),
        ("accuracy_m", 10000.1),
        ("speed_kmh", -0.1),
        ("speed_kmh", 300.1),
        ("heading_deg", -0.1),
        ("heading_deg", 360.0),
        ("battery_pct", -1),
        ("battery_pct", 101),
    ],
)
def test_values_just_past_the_limit_are_out_of_range(field: str, value: float) -> None:
    assert _reason(_raw(**{field: value})) is RejectionReason.OUT_OF_RANGE


@pytest.mark.unit
def test_future_timestamp_exactly_at_tolerance_is_accepted() -> None:
    assert _reason(_raw(recorded_at=NOW + timedelta(minutes=5))) is None


@pytest.mark.unit
def test_future_timestamp_past_tolerance_is_rejected() -> None:
    raw = _raw(recorded_at=NOW + timedelta(minutes=5, microseconds=1))
    assert _reason(raw) is RejectionReason.FUTURE_TIMESTAMP


@pytest.mark.unit
def test_timestamp_exactly_at_the_offline_window_is_accepted() -> None:
    assert _reason(_raw(recorded_at=NOW - timedelta(hours=24))) is None


@pytest.mark.unit
def test_timestamp_older_than_the_offline_window_is_too_old() -> None:
    raw = _raw(recorded_at=NOW - timedelta(hours=24, microseconds=1))
    assert _reason(raw) is RejectionReason.TOO_OLD


@pytest.mark.unit
def test_naive_timestamp_is_invalid_format() -> None:
    assert _reason(_raw(recorded_at=datetime(2026, 12, 5, 15, 0, 0))) is (  # noqa: DTZ001
        RejectionReason.INVALID_FORMAT
    )


@pytest.mark.unit
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_numbers_are_invalid_format(value: float) -> None:
    assert _reason(_raw(lat=value)) is RejectionReason.INVALID_FORMAT
    assert _reason(_raw(speed_kmh=value)) is RejectionReason.INVALID_FORMAT


@pytest.mark.unit
def test_optional_fields_may_be_absent() -> None:
    raw = _raw(accuracy_m=None, speed_kmh=None, heading_deg=None, battery_pct=None)
    assert isinstance(POLICY.validate(raw, NOW), TelemetryPoint)


@pytest.mark.unit
def test_rejection_keeps_the_event_id() -> None:
    result = POLICY.validate(_raw(lat=91), NOW)

    assert result == RejectedPoint(event_id=EVENT_ID, reason=RejectionReason.OUT_OF_RANGE)


@pytest.mark.unit
def test_judge_splits_a_batch_into_accepted_and_rejected_points() -> None:
    verdict = POLICY.judge(
        [_raw(event_id=uuid.UUID(int=1)), _raw(event_id=uuid.UUID(int=2), lat=91)], NOW
    )

    assert [p.event_id for p in verdict.accepted] == [uuid.UUID(int=1)]
    assert [(r.event_id, r.reason) for r in verdict.rejected] == [
        (uuid.UUID(int=2), RejectionReason.OUT_OF_RANGE)
    ]


@pytest.mark.unit
def test_judge_raises_when_every_point_is_rejected() -> None:
    with pytest.raises(AllPointsRejected) as excinfo:
        POLICY.judge([_raw(lat=91), _raw(lon=181)], NOW)

    assert len(excinfo.value.rejected) == 2
