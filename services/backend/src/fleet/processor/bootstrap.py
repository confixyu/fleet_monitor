"""Composition root: the only place where dependencies are built and wired (ADR-018).

One process runs the Kafka consumer loop and the health server; both stop in order on SIGTERM.
"""

import asyncio
import contextlib
import logging
import signal
import ssl
from collections.abc import Awaitable, Callable, Generator
from pathlib import Path

import asyncpg
import uvicorn
from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError

from fleet.processor.application.use_cases.process_telemetry_batch import ProcessTelemetryBatch
from fleet.processor.infrastructure.postgres_telemetry_history import PostgresTelemetryHistory
from fleet.processor.interfaces.http.health import create_health_app
from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.shared.config import ProcessorSettings, load_processor_settings
from fleet.shared.logging import configure_logging, log_event
from fleet.shared.resilience import BackoffPolicy, retry_with_backoff

SERVICE_NAME = "processor"
DEFAULT_SASL_MECHANISM = "PLAIN"  # aiokafka validates it even when the protocol has no SASL
logger = logging.getLogger(__name__)
# Errors of a database or broker that is not accepting connections yet.
_STARTUP_RETRYABLE = (
    OSError,
    TimeoutError,
    KafkaError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
)


class _HealthServer(uvicorn.Server):
    """uvicorn without its own signal handlers: SIGTERM belongs to the whole process."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


def _build_kafka_consumer(settings: ProcessorSettings) -> AIOKafkaConsumer:
    uses_tls = "SSL" in settings.kafka_security_protocol
    return AIOKafkaConsumer(
        settings.kafka_topic_telemetry_raw,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.kafka_consumer_group,
        enable_auto_commit=False,  # offsets are committed only after persisting
        auto_offset_reset="earliest",
        security_protocol=settings.kafka_security_protocol,
        sasl_mechanism=settings.kafka_sasl_mechanism or DEFAULT_SASL_MECHANISM,
        ssl_context=ssl.create_default_context() if uses_tls else None,
        max_poll_interval_ms=settings.kafka_max_poll_interval_ms,
        session_timeout_ms=settings.kafka_session_timeout_ms,
        request_timeout_ms=settings.kafka_request_timeout_ms,
    )


async def _start_kafka_consumer(settings: ProcessorSettings) -> AIOKafkaConsumer:
    kafka = _build_kafka_consumer(settings)
    try:
        await kafka.start()
    except BaseException:
        await kafka.stop()  # releases the half-open client before the next attempt
        raise
    return kafka


async def _with_startup_retries[T](
    name: str, operation: Callable[[], Awaitable[T]], settings: ProcessorSettings
) -> T:
    """Retry a dependency that is not up yet, for at most `startup_timeout_s`, then give up."""

    async def _log_and_sleep(delay_s: float) -> None:
        log_event(
            logger,
            "startup_dependency_unavailable",
            level=logging.WARNING,
            dependency=name,
            retry_in_s=round(delay_s, 2),
        )
        await asyncio.sleep(delay_s)

    try:
        async with asyncio.timeout(settings.startup_timeout_s):
            return await retry_with_backoff(
                operation,
                retryable=_STARTUP_RETRYABLE,
                policy=BackoffPolicy(settings.startup_retry_base_s, settings.startup_retry_max_s),
                sleep=_log_and_sleep,
            )
    except TimeoutError:
        log_event(
            logger,
            "startup_dependency_unavailable",
            level=logging.ERROR,
            dependency=name,
            gave_up_after_s=settings.startup_timeout_s,
        )
        raise


def _read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").rstrip("\r\n")


async def _create_pool(settings: ProcessorSettings) -> asyncpg.Pool:
    password = await asyncio.to_thread(_read_secret, settings.processor_db_password_file)
    pool = await asyncpg.create_pool(
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        user=settings.processor_db_user,
        password=password,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        command_timeout=settings.db_query_timeout_s,
    )
    if pool is None:  # asyncpg's stubs allow it; create_pool only returns a pool
        raise RuntimeError("could not create the database pool")
    return pool


async def run_processor(settings: ProcessorSettings, stop: asyncio.Event) -> None:
    """Run until `stop` is set or the consumer dies, then shut down in order.

    Order: finish and commit the batch in progress, leave the consumer group, close the
    database pool, stop the health server.
    """
    pool = await _with_startup_retries("database", lambda: _create_pool(settings), settings)
    try:
        kafka = await _with_startup_retries(
            "kafka", lambda: _start_kafka_consumer(settings), settings
        )
        try:
            await _serve(settings, stop, kafka, pool)
        finally:
            await kafka.stop()
    finally:
        await pool.close()


async def _serve(
    settings: ProcessorSettings,
    stop: asyncio.Event,
    kafka: AIOKafkaConsumer,
    pool: asyncpg.Pool,
) -> None:
    consumer = TelemetryConsumer(
        kafka,
        ProcessTelemetryBatch(PostgresTelemetryHistory(pool, settings.db_query_timeout_s)),
        ConsumerConfig(
            max_records=settings.consumer_max_records,
            timeout_ms=settings.consumer_timeout_ms,
            db_backoff=BackoffPolicy(settings.db_retry_base_s, settings.db_retry_max_s),
            paused_reminder_s=settings.consumer_paused_reminder_s,
        ),
        stop,
    )
    consumer_task = asyncio.create_task(consumer.run())
    health = _HealthServer(
        uvicorn.Config(
            create_health_app(lambda: not consumer_task.done(), consumer.paused_partitions),
            host=settings.health_host,
            port=settings.health_port,
            log_config=None,
        )
    )
    health_task = asyncio.create_task(health.serve())
    stop_task = asyncio.create_task(stop.wait())
    log_event(logger, "processor_started")
    try:
        await asyncio.wait({consumer_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop.set()  # also covers the consumer dying on its own
        stop_task.cancel()
        try:
            await consumer_task  # finishes the batch in progress; re-raises a crash
        finally:
            health.should_exit = True
            await health_task
            log_event(logger, "processor_stopped")


def main() -> None:
    """Entry point: `python -m fleet.processor.bootstrap`."""
    settings = load_processor_settings()
    configure_logging(SERVICE_NAME, settings.log_level)

    async def _run() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(signum, stop.set)
        await run_processor(settings, stop)

    asyncio.run(_run())


if __name__ == "__main__":
    main()
