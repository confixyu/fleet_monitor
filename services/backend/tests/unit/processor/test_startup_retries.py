"""R7: the processor waits a bounded time for the database and Kafka at startup."""

import logging

import pytest
from aiokafka.errors import KafkaConnectionError

from fleet.processor.bootstrap import _with_startup_retries
from fleet.shared.config import ProcessorSettings, load_processor_settings

pytestmark = pytest.mark.unit

ENV = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
    "DB_HOST": "db",
    "DB_NAME": "fleet",
    "PROCESSOR_DB_PASSWORD_FILE": "/run/secrets/processor_rw_password",
    "STARTUP_TIMEOUT_S": "0.3",
    "STARTUP_RETRY_BASE_S": "0.01",
    "STARTUP_RETRY_MAX_S": "0.02",
}


def _settings() -> ProcessorSettings:
    return load_processor_settings(ENV)


async def test_a_dependency_that_comes_up_late_is_waited_for(
    caplog: pytest.LogCaptureFixture,
) -> None:
    attempts = 0

    async def start() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 4:
            raise KafkaConnectionError("not yet")
        return "up"

    caplog.set_level(logging.INFO)
    assert await _with_startup_retries("kafka", start, _settings()) == "up"

    assert attempts == 4
    assert (
        len([r for r in caplog.records if r.getMessage() == "startup_dependency_unavailable"]) == 3
    )


async def test_a_dependency_that_never_comes_up_ends_with_an_error_after_the_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def start() -> str:
        raise ConnectionRefusedError

    caplog.set_level(logging.INFO)
    with pytest.raises(TimeoutError):
        await _with_startup_retries("database", start, _settings())

    assert any(
        r.getMessage() == "startup_dependency_unavailable" and r.levelno == logging.ERROR
        for r in caplog.records
    )


async def test_an_unexpected_error_is_not_retried() -> None:
    attempts = 0

    async def start() -> str:
        nonlocal attempts
        attempts += 1
        raise ValueError("bug")

    with pytest.raises(ValueError, match="bug"):
        await _with_startup_retries("database", start, _settings())

    assert attempts == 1
