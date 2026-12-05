"""AcceptTelemetryBatch: partial acceptance, identity from the token, publish failures."""

import uuid
from datetime import timedelta

import pytest

from fleet.ingestion.application.use_cases.accept_telemetry_batch import (
    AcceptTelemetryBatch,
    TelemetryBatch,
)
from fleet.ingestion.domain.errors import AllPointsRejected, PublishUnavailable
from fleet.ingestion.domain.points import RawPoint, RejectionReason
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.domain.values import DeviceId, VehicleId
from tests.fakes.clock import T0, FixedClock
from tests.fakes.event_publisher import RecordingEventPublisher

VEHICLE = VehicleId(uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f"))
DEVICE = DeviceId(uuid.UUID("7a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"))
BATCH_ID = uuid.UUID("0193a6c2-7b1e-7c3a-9f10-2b4c6d8e0a11")
POLICY = PointValidationPolicy(future_tolerance=timedelta(minutes=5), max_age=timedelta(hours=24))


def _point(n: int, **overrides: object) -> RawPoint:
    values: dict[str, object] = {
        "event_id": uuid.UUID(int=n),
        "recorded_at": T0,
        "lat": 4.65,
        "lon": -74.08,
    }
    values.update(overrides)
    return RawPoint(**values)  # type: ignore[arg-type]


def _batch(*points: RawPoint) -> TelemetryBatch:
    return TelemetryBatch(batch_id=BATCH_ID, vehicle_id=VEHICLE, device_id=DEVICE, points=points)


def _use_case(publisher: RecordingEventPublisher) -> AcceptTelemetryBatch:
    return AcceptTelemetryBatch(publisher=publisher, clock=FixedClock(T0), policy=POLICY)


@pytest.mark.unit
async def test_partial_batch_publishes_only_the_accepted_points() -> None:
    publisher = RecordingEventPublisher()

    result = await _use_case(publisher).execute(
        _batch(_point(1), _point(2), _point(3), _point(4, lat=91))
    )

    assert result.batch_id == BATCH_ID
    assert result.accepted == (uuid.UUID(int=1), uuid.UUID(int=2), uuid.UUID(int=3))
    assert [(r.event_id, r.reason) for r in result.rejected] == [
        (uuid.UUID(int=4), RejectionReason.OUT_OF_RANGE)
    ]
    assert [p.point.event_id for p in publisher.published] == list(result.accepted)
    assert publisher.calls == 1


@pytest.mark.unit
async def test_published_points_carry_the_identity_and_server_time() -> None:
    publisher = RecordingEventPublisher()

    await _use_case(publisher).execute(_batch(_point(1)))

    (published,) = publisher.published
    assert published.vehicle_id == VEHICLE
    assert published.device_id == DEVICE
    assert published.batch_id == BATCH_ID
    assert published.received_at.value == T0


@pytest.mark.unit
async def test_all_points_rejected_raises_and_publishes_nothing() -> None:
    publisher = RecordingEventPublisher()

    with pytest.raises(AllPointsRejected) as excinfo:
        await _use_case(publisher).execute(_batch(_point(1, lat=91), _point(2, lon=181)))

    assert len(excinfo.value.rejected) == 2
    assert publisher.calls == 0


@pytest.mark.unit
async def test_publish_failure_surfaces_as_publish_unavailable() -> None:
    publisher = RecordingEventPublisher(fail=True)

    with pytest.raises(PublishUnavailable):
        await _use_case(publisher).execute(_batch(_point(1)))

    assert publisher.published == []


@pytest.mark.unit
async def test_resending_the_same_batch_is_accepted_both_times() -> None:
    publisher = RecordingEventPublisher()
    use_case = _use_case(publisher)

    first = await use_case.execute(_batch(_point(1)))
    second = await use_case.execute(_batch(_point(1)))

    assert first.accepted == second.accepted
