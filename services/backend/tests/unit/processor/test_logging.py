"""Processor logs carry counts and duration, never coordinates or message content (D5)."""

import asyncio
import io
import json
import logging
import uuid
from collections.abc import Iterator

import pytest

from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.shared.logging import configure_logging
from fleet.shared.resilience import BackoffPolicy
from tests.fakes.dead_letter_queue import InMemoryDeadLetterQueue
from tests.fakes.kafka_client import FakeKafkaClient
from tests.fakes.telemetry_history import InMemoryTelemetryHistory
from tests.fakes.tracking import InMemoryTrackingStore, InMemoryZoneLocator, build_process_batch
from tests.support.telemetry_messages import message_without_vehicle_id, point_message
from tests.support.tracking import CRITICAL, new_tracking

pytestmark = pytest.mark.unit

LAT, LON = 4.653312345, -74.083698765
CONFIG = ConsumerConfig(500, 200, BackoffPolicy(base_s=0.001, max_s=0.002), 60.0)


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="processor", level="DEBUG", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


def _entries(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


async def test_a_processed_batch_logs_counts_and_duration_without_coordinates(
    log_stream: io.StringIO,
) -> None:
    client = FakeKafkaClient()
    position = {"lat": LAT, "lon": LON}
    client.queue_poll(
        0, point_message(1, 0, position=position), point_message(1, 0, position=position)
    )
    consumer = TelemetryConsumer(
        client,
        build_process_batch(InMemoryTelemetryHistory()),
        InMemoryDeadLetterQueue(),
        CONFIG,
        asyncio.Event(),
    )

    await consumer.run_once()

    entry = next(e for e in _entries(log_stream) if e["event"] == "batch_processed")
    assert (entry["points"], entry["inserted"], entry["duplicates"]) == (2, 1, 1)
    assert isinstance(entry["duration_ms"], int | float)
    output = log_stream.getvalue()
    assert str(LAT) not in output
    assert str(LON) not in output
    assert '"lat"' not in output
    assert '"lon"' not in output


async def test_a_contract_violation_logs_partition_offset_and_reason_only(
    log_stream: io.StringIO,
) -> None:
    client = FakeKafkaClient()
    client.queue_poll(2, message_without_vehicle_id(1, 0), first_offset=41)
    consumer = TelemetryConsumer(
        client,
        build_process_batch(InMemoryTelemetryHistory()),
        InMemoryDeadLetterQueue(),
        CONFIG,
        asyncio.Event(),
    )

    await consumer.run_once()

    entry = next(e for e in _entries(log_stream) if e["event"] == "message_contract_violation")
    assert (entry["partition"], entry["offset"]) == (2, 41)
    assert "vehicle_id" in str(entry["reason"])
    output = log_stream.getvalue()
    assert str(uuid.UUID(int=1001)) not in output  # the device_id of the message
    assert "4.6533" not in output


STOP_MINUTES = 21
STEP_S = 30


async def test_a_tracked_batch_logs_state_stop_and_alert_counts_without_coordinates(
    log_stream: io.StringIO,
) -> None:
    client = FakeKafkaClient()
    steps = STOP_MINUTES * 60 // STEP_S + 1
    position = {"lat": LAT, "lon": LON}
    client.queue_poll(0, *(point_message(1, n * STEP_S, position=position) for n in range(steps)))
    tracking = new_tracking(1)
    store = InMemoryTrackingStore({tracking.vehicle_id: tracking.plate})
    batch = build_process_batch(
        InMemoryTelemetryHistory(), store, InMemoryZoneLocator(lambda _p: [CRITICAL])
    )
    consumer = TelemetryConsumer(client, batch, InMemoryDeadLetterQueue(), CONFIG, asyncio.Event())

    await consumer.run_once()

    entry = next(e for e in _entries(log_stream) if e["event"] == "batch_processed")
    assert (entry["applied"], entry["late"]) == (steps, 0)
    assert entry["state_changes"] == 2  # unknown to moving, then moving to stopped
    assert (entry["stops_opened"], entry["stops_closed"], entry["alerts"]) == (1, 0, 1)
    output = log_stream.getvalue()
    assert str(LAT) not in output
    assert str(LON) not in output
    assert '"lat"' not in output
