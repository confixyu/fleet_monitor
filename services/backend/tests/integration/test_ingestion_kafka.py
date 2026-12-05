"""KafkaEventPublisher against a real broker: ordering by key, headers, broker outage."""

import asyncio
import contextlib
import json
import uuid
from datetime import UTC, datetime

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition

from fleet.ingestion.domain.errors import PublishUnavailable
from fleet.ingestion.domain.points import AcceptedTelemetryPoint, TelemetryPoint
from fleet.ingestion.domain.values import DeviceId, EventTime, GeoPoint, ReceivedTime, VehicleId
from fleet.ingestion.infrastructure.kafka_publisher import KafkaEventPublisher
from fleet.ingestion.infrastructure.telemetry_point_mapper import TelemetryPointMapper
from fleet.shared.tracing import bind_traceparent
from tests.integration.conftest import KafkaBroker
from tests.integration.kafka_tools import create_topic

TOPIC = "telemetry.raw.v1"
PARTITIONS = 12
PUBLISH_TIMEOUT_S = 3.0
PRODUCER_STOP_TIMEOUT_S = 5.0
NOW = datetime(2026, 12, 5, 15, 0, 0, tzinfo=UTC)
TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"

pytestmark = pytest.mark.integration


def _point(vehicle: int, n: int) -> AcceptedTelemetryPoint:
    return AcceptedTelemetryPoint(
        point=TelemetryPoint(
            event_id=uuid.uuid4(),
            recorded_at=EventTime(NOW),
            position=GeoPoint(4.65, -74.08 + n * 1e-5),
        ),
        vehicle_id=VehicleId(uuid.UUID(int=vehicle)),
        device_id=DeviceId(uuid.UUID(int=1000 + vehicle)),
        batch_id=uuid.UUID(int=999),
        received_at=ReceivedTime(NOW),
    )


def _producer(bootstrap: str) -> AIOKafkaProducer:
    return AIOKafkaProducer(bootstrap_servers=bootstrap, acks="all", enable_idempotence=True)


async def test_points_of_a_vehicle_land_in_one_partition_keyed_by_vehicle_id(
    kafka_broker: KafkaBroker,
) -> None:
    await create_topic(kafka_broker.bootstrap_servers, TOPIC, PARTITIONS)
    producer = _producer(kafka_broker.bootstrap_servers)
    await producer.start()
    try:
        publisher = KafkaEventPublisher(producer, TelemetryPointMapper(), TOPIC, PUBLISH_TIMEOUT_S)
        bind_traceparent(TRACEPARENT)
        vehicles = (1, 2, 3, 4)
        for round_ in range(5):
            await publisher.publish_many([_point(v, round_) for v in vehicles])
    finally:
        bind_traceparent(None)
        await producer.stop()

    consumer = AIOKafkaConsumer(
        bootstrap_servers=kafka_broker.bootstrap_servers, enable_auto_commit=False
    )
    await consumer.start()
    try:
        consumer.assign([TopicPartition(TOPIC, p) for p in range(PARTITIONS)])
        await consumer.seek_to_beginning()
        partitions_by_vehicle: dict[str, set[int]] = {}
        received = 0
        while received < 20:
            batches = await consumer.getmany(timeout_ms=5000)
            assert batches, "timed out waiting for published messages"
            for records in batches.values():
                for record in records:
                    received += 1
                    body = json.loads(record.value)
                    assert record.key == body["vehicle_id"].encode()
                    assert dict(record.headers)["traceparent"] == TRACEPARENT.encode()
                    partitions_by_vehicle.setdefault(body["vehicle_id"], set()).add(
                        record.partition
                    )
    finally:
        await consumer.stop()

    assert len(partitions_by_vehicle) == len(vehicles)
    assert all(len(parts) == 1 for parts in partitions_by_vehicle.values())


async def test_stopped_broker_raises_publish_unavailable(kafka_broker: KafkaBroker) -> None:
    await create_topic(kafka_broker.bootstrap_servers, TOPIC, PARTITIONS)
    producer = _producer(kafka_broker.bootstrap_servers)
    await producer.start()
    publisher = KafkaEventPublisher(producer, TelemetryPointMapper(), TOPIC, PUBLISH_TIMEOUT_S)
    await publisher.publish_many([_point(1, 0)])  # healthy first

    kafka_broker.stop()

    try:
        with pytest.raises(PublishUnavailable):
            await publisher.publish_many([_point(1, 1)])
    finally:
        # With the broker gone, stop() cannot flush; it must not hang the process forever.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(producer.stop(), timeout=PRODUCER_STOP_TIMEOUT_S)
