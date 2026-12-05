"""The Kafka producer is started with bounded retries, then startup fails (R7)."""

import io
import json
import logging
from collections.abc import Iterator

import pytest
from aiokafka.errors import KafkaConnectionError

from fleet.ingestion.infrastructure.producer_startup import (
    StartupDependencyUnavailable,
    start_with_retry,
)
from fleet.shared.logging import configure_logging
from fleet.shared.resilience import BackoffPolicy

BACKOFF = BackoffPolicy(base_s=0.001, max_s=0.005)


class FlakyProducer:
    """Fails to start `failures` times, then starts; every instance is recorded."""

    built: list["FlakyProducer"] = []  # noqa: RUF012 - reset by the fixture
    failures = 0

    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        FlakyProducer.built.append(self)

    async def start(self) -> None:
        if len(FlakyProducer.built) <= FlakyProducer.failures:
            raise KafkaConnectionError("no broker")
        self.started = True

    async def stop(self) -> None:
        self.stopped = True


@pytest.fixture(autouse=True)
def reset() -> None:
    FlakyProducer.built = []
    FlakyProducer.failures = 0


@pytest.fixture
def log_stream() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(service="ingestion", level="INFO", stream=stream)
    yield stream
    logging.getLogger().handlers.clear()


@pytest.mark.unit
async def test_a_broker_that_comes_up_late_is_waited_for() -> None:
    FlakyProducer.failures = 3

    producer = await start_with_retry(FlakyProducer, timeout_s=5.0, backoff=BACKOFF)

    assert producer.started
    assert len(FlakyProducer.built) == 4
    assert all(p.stopped for p in FlakyProducer.built[:3])  # failed attempts are cleaned up


@pytest.mark.unit
async def test_a_broker_that_never_comes_up_ends_startup_with_a_log_event(
    log_stream: io.StringIO,
) -> None:
    FlakyProducer.failures = 10**6

    with pytest.raises(StartupDependencyUnavailable):
        await start_with_retry(FlakyProducer, timeout_s=0.05, backoff=BACKOFF)

    (entry,) = [json.loads(line) for line in log_stream.getvalue().splitlines()]
    assert entry["event"] == "startup_dependency_unavailable"
    assert entry["dependency"] == "kafka"
    assert entry["level"] == "ERROR"
