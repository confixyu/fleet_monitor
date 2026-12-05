"""ProcessTelemetryBatch persists a batch and reports inserted and duplicate counts."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from fleet.processor.application.use_cases.process_telemetry_batch import ProcessTelemetryBatch
from fleet.processor.domain.errors import HistoryUnavailable
from fleet.processor.domain.points import TelemetryPoint
from fleet.processor.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from tests.fakes.telemetry_history import InMemoryTelemetryHistory

T0 = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)

pytestmark = pytest.mark.unit


def _point(vehicle: int = 1, seconds: int = 0) -> TelemetryPoint:
    return TelemetryPoint(
        event_id=uuid.uuid4(),
        vehicle_id=VehicleId(uuid.UUID(int=vehicle)),
        device_id=DeviceId(uuid.UUID(int=1000 + vehicle)),
        recorded_at=EventTime(T0 + timedelta(seconds=seconds)),
        received_at=ReceivedTime(T0 + timedelta(seconds=seconds + 2)),
        position=GeoPoint(4.65, -74.08),
    )


async def test_new_points_are_inserted() -> None:
    history = InMemoryTelemetryHistory()

    summary = await ProcessTelemetryBatch(history).execute([_point(seconds=0), _point(seconds=5)])

    assert (summary.inserted, summary.duplicates) == (2, 0)
    assert len(history.rows) == 2


async def test_a_duplicate_does_not_duplicate() -> None:
    history = InMemoryTelemetryHistory()
    use_case = ProcessTelemetryBatch(history)
    await use_case.execute([_point(seconds=0)])

    summary = await use_case.execute([_point(seconds=0), _point(seconds=5)])

    assert (summary.inserted, summary.duplicates) == (1, 1)
    assert len(history.rows) == 2


async def test_the_same_instant_of_two_vehicles_is_not_a_duplicate() -> None:
    history = InMemoryTelemetryHistory()

    summary = await ProcessTelemetryBatch(history).execute([_point(1), _point(2)])

    assert (summary.inserted, summary.duplicates) == (2, 0)


async def test_an_empty_batch_touches_nothing() -> None:
    history = InMemoryTelemetryHistory()

    summary = await ProcessTelemetryBatch(history).execute([])

    assert (summary.inserted, summary.duplicates) == (0, 0)
    assert history.calls == 0


async def test_a_database_failure_propagates() -> None:
    history = InMemoryTelemetryHistory(failures=1)

    with pytest.raises(HistoryUnavailable):
        await ProcessTelemetryBatch(history).execute([_point()])
