"""KafkaEventPublisher: confirmation, timeout and no orphaned acknowledgement futures (R9)."""

import asyncio
import uuid

import pytest

from fleet.ingestion.domain.errors import PublishUnavailable
from fleet.ingestion.domain.points import AcceptedTelemetryPoint, TelemetryPoint
from fleet.ingestion.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from fleet.ingestion.infrastructure.kafka_publisher import KafkaEventPublisher
from fleet.ingestion.infrastructure.telemetry_point_mapper import TelemetryPointMapper
from tests.fakes.clock import T0
from tests.fakes.kafka_producer import FakeProducer

TIMEOUT_S = 0.05


def _points(count: int) -> list[AcceptedTelemetryPoint]:
    return [
        AcceptedTelemetryPoint(
            point=TelemetryPoint(
                event_id=uuid.UUID(int=n), recorded_at=EventTime(T0), position=GeoPoint(4.6, -74.0)
            ),
            vehicle_id=VehicleId(uuid.UUID(int=1)),
            device_id=DeviceId(uuid.UUID(int=2)),
            batch_id=uuid.UUID(int=3),
            received_at=ReceivedTime(T0),
        )
        for n in range(count)
    ]


def _publisher(producer: FakeProducer) -> KafkaEventPublisher:
    return KafkaEventPublisher(
        producer,  # type: ignore[arg-type]
        TelemetryPointMapper(),
        "telemetry.raw.v1",
        TIMEOUT_S,
    )


async def _settle(producer: FakeProducer, *confirmed: int) -> None:
    await asyncio.sleep(0)  # let the publisher reach its `await` on the acknowledgements
    for index in confirmed:
        producer.confirm(index)


@pytest.mark.unit
async def test_returns_once_every_point_is_confirmed() -> None:
    producer = FakeProducer()
    publisher = _publisher(producer)

    task = asyncio.create_task(publisher.publish_many(_points(2)))
    await asyncio.sleep(0.01)
    await _settle(producer, 0, 1)

    await task
    assert all(f.done() and not f.cancelled() for f in producer.acknowledgements)


@pytest.mark.unit
async def test_timeout_is_publish_unavailable_and_leaves_no_pending_future() -> None:
    producer = FakeProducer()

    with pytest.raises(PublishUnavailable):
        await _publisher(producer).publish_many(_points(3))  # nobody confirms

    assert len(producer.acknowledgements) == 3
    assert all(f.done() for f in producer.acknowledgements)


@pytest.mark.unit
async def test_timeout_while_still_sending_cancels_the_acknowledgements_already_obtained() -> None:
    producer = FakeProducer()
    producer.hang_send_after = 1  # the second `send` never returns

    with pytest.raises(PublishUnavailable):
        await _publisher(producer).publish_many(_points(3))

    assert len(producer.acknowledgements) == 1
    assert all(f.done() for f in producer.acknowledgements)


@pytest.mark.unit
async def test_one_failed_point_fails_the_batch_and_no_future_is_left_pending() -> None:
    producer = FakeProducer()
    publisher = _publisher(producer)

    task = asyncio.create_task(publisher.publish_many(_points(3)))
    await asyncio.sleep(0.01)
    producer.fail(0)
    producer.fail(2)  # a second failure that nobody would await after the first one raised

    with pytest.raises(PublishUnavailable):
        await task

    assert all(f.done() for f in producer.acknowledgements)
