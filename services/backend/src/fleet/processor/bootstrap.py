"""Composition root: the only place where dependencies are built and wired (ADR-018).

One process runs the Kafka consumer loop, the outbox relay, the sweeper and the health server;
all of them stop in order on SIGTERM.
"""

import asyncio
import contextlib
import functools
import logging
import signal
import ssl
from collections.abc import Awaitable, Callable, Generator, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Protocol

import asyncpg
import uvicorn
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaError, UnknownTopicOrPartitionError

from fleet.processor.application.use_cases.process_telemetry_batch import ProcessTelemetryBatch
from fleet.processor.application.use_cases.sweep_vehicle_states import SweepVehicleStates
from fleet.processor.domain.alert_policy import ProlongedStopInCriticalZone
from fleet.processor.domain.stop_rules import StopDetectionRules
from fleet.processor.domain.tracking import TrackingConfig
from fleet.processor.infrastructure.kafka_dead_letter_queue import KafkaDeadLetterQueue
from fleet.processor.infrastructure.outbox_relay import OutboxRelay, OutboxRelayConfig
from fleet.processor.infrastructure.postgis_zone_locator import PostgisZoneLocator
from fleet.processor.infrastructure.postgres_telemetry_history import PostgresTelemetryHistory
from fleet.processor.infrastructure.postgres_unit_of_work import PostgresUnitOfWork
from fleet.processor.infrastructure.server_clock import ServerClock
from fleet.processor.infrastructure.tracking_event_mappers import TrackingEventMapper
from fleet.processor.interfaces.http.health import WorkerFailureWatch, create_health_app
from fleet.processor.interfaces.kafka.consumer import ConsumerConfig, TelemetryConsumer
from fleet.processor.interfaces.scheduler.outbox_loop import OutboxLoop, OutboxLoopConfig
from fleet.processor.interfaces.scheduler.sweep_loop import SweepLoop
from fleet.shared.clock import SystemClock
from fleet.shared.config import ConfigurationError, ProcessorSettings, load_processor_settings
from fleet.shared.logging import configure_logging, log_event
from fleet.shared.resilience import BackoffPolicy, retry_with_backoff
from fleet.shared.shutdown import ShutdownDeadline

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


def _build_producer(settings: ProcessorSettings) -> AIOKafkaProducer:
    """The one producer of the process: the outbox relay and the dead-letter queue share it."""
    uses_tls = "SSL" in settings.kafka_security_protocol
    return AIOKafkaProducer(
        bootstrap_servers=settings.kafka_bootstrap_servers,
        acks="all",
        enable_idempotence=True,
        security_protocol=settings.kafka_security_protocol,
        sasl_mechanism=settings.kafka_sasl_mechanism or DEFAULT_SASL_MECHANISM,
        ssl_context=ssl.create_default_context() if uses_tls else None,
    )


async def _start_producer(settings: ProcessorSettings) -> AIOKafkaProducer:
    producer = _build_producer(settings)
    try:
        await producer.start()
    except BaseException:
        await producer.stop()
        raise
    return producer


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


class _TopicProbe(Protocol):
    """The part of `AIOKafkaProducer` that tells whether a topic exists."""

    async def partitions_for(self, topic: str) -> set[int]: ...


async def _ensure_topics_exist(probe: _TopicProbe, topics: Sequence[str]) -> None:
    """Fail the startup if a configured topic is missing, instead of failing on every publish.

    A missing topic is a deployment error (`kafka-init` did not create it, a name was mistyped),
    and the outbox relay would block on it forever. Only "unknown topic" counts: a broker that
    does not answer raises its own error, which the startup retries cover.
    """
    outcomes = await asyncio.gather(
        *(probe.partitions_for(topic) for topic in topics), return_exceptions=True
    )
    missing = []
    for topic, outcome in zip(topics, outcomes, strict=True):
        if isinstance(outcome, UnknownTopicOrPartitionError):
            missing.append(topic)
        elif isinstance(outcome, BaseException):
            raise outcome
    if missing:
        log_event(logger, "startup_topics_missing", level=logging.ERROR, topics=missing)
        raise ConfigurationError("topics do not exist: " + ", ".join(missing))


def _configured_topics(settings: ProcessorSettings) -> list[str]:
    return [
        settings.kafka_topic_telemetry_raw,
        settings.kafka_topic_state_changed,
        settings.kafka_topic_alerts,
        settings.kafka_topic_dlq,
    ]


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


async def _close_within(
    name: str,
    close: Callable[[], Awaitable[None]],
    settings: ProcessorSettings,
    deadline: ShutdownDeadline,
) -> None:
    """Close a resource, giving up at its own cap or at the shutdown deadline, whichever first."""
    try:
        async with asyncio.timeout(deadline.remaining(settings.shutdown_close_timeout_s)):
            await close()
    except TimeoutError:
        log_event(logger, "shutdown_close_timed_out", level=logging.ERROR, resource=name)


async def run_processor(settings: ProcessorSettings, stop: asyncio.Event) -> None:
    """Run until `stop` is set or a task dies, then shut down in order.

    Order: the consumer finishes and commits the batch in progress, the sweeper ends the sweep in
    progress and the relay ends its pass (all three at once); then, with nothing left registering
    events, one last short attempt to publish the outbox; then the health server stops, the
    consumer leaves the group, the producer is flushed and closed and the database pool is closed.
    One deadline counted from the stop signal covers all of it, and each step also has its cap.

    Only a failure at startup (dependencies that never come up, bad configuration, a configured
    topic that does not exist) or the death of the consumer ends the process on its own; the
    sweeper and the relay survive their errors.
    """
    deadline = ShutdownDeadline(settings.shutdown_deadline_s)
    async with contextlib.AsyncExitStack() as resources:  # closes in reverse order
        pool = await _with_startup_retries("database", lambda: _create_pool(settings), settings)
        resources.push_async_callback(
            _close_within, "database-pool", pool.close, settings, deadline
        )
        producer = await _with_startup_retries(
            "kafka-producer", lambda: _start_producer(settings), settings
        )
        resources.push_async_callback(
            _close_within, "kafka-producer", producer.stop, settings, deadline
        )
        await _with_startup_retries(
            "kafka-topics",
            lambda: _ensure_topics_exist(producer, _configured_topics(settings)),
            settings,
        )
        kafka = await _with_startup_retries(
            "kafka", lambda: _start_kafka_consumer(settings), settings
        )
        resources.push_async_callback(
            _close_within, "kafka-consumer", kafka.stop, settings, deadline
        )
        await _serve(settings, stop, _Wiring(kafka, producer, pool), deadline)


@dataclass(frozen=True, slots=True)
class _Wiring:
    """The connections the process opened."""

    kafka: AIOKafkaConsumer
    producer: AIOKafkaProducer
    pool: asyncpg.Pool


@dataclass(frozen=True, slots=True)
class _Signals:
    """`stop` ends the process; `wake_relay` tells the relay the consumer stored a batch."""

    stop: asyncio.Event
    wake_relay: asyncio.Event


@dataclass(frozen=True, slots=True)
class _Workers:
    """The three long-running tasks of the process."""

    consumer: asyncio.Task[None]
    sweeper: asyncio.Task[None]
    relay: asyncio.Task[None]

    def all(self) -> list[asyncio.Task[None]]:
        return [self.consumer, self.sweeper, self.relay]


class _Flushable(Protocol):
    """The part of the relay loop the shutdown uses."""

    async def flush(self, timeout_s: float) -> None: ...


@dataclass(frozen=True, slots=True)
class _Tracking:
    """What the consumer and the sweeper both need, built once from the settings."""

    config: TrackingConfig
    policy: ProlongedStopInCriticalZone
    mapper: TrackingEventMapper


def _tracking(settings: ProcessorSettings) -> _Tracking:
    rules = StopDetectionRules(
        speed_kmh=settings.stop_speed_kmh,
        radius_m=settings.stop_radius_m,
        min_seconds=settings.stop_min_seconds,
        exit_speed_kmh=settings.stop_exit_speed_kmh,
        exit_radius_m=settings.stop_exit_radius_m,
    )
    return _Tracking(
        config=TrackingConfig(
            rules=rules,
            live_threshold=timedelta(seconds=settings.live_threshold_s),
            offline_after=timedelta(minutes=settings.offline_after_minutes),
        ),
        policy=ProlongedStopInCriticalZone(timedelta(minutes=settings.stop_alert_minutes)),
        mapper=TrackingEventMapper(settings.kafka_topic_state_changed, settings.kafka_topic_alerts),
    )


def _build_consumer(
    settings: ProcessorSettings,
    wiring: _Wiring,
    tracking: _Tracking,
    signals: _Signals,
) -> TelemetryConsumer:
    timeout_s = settings.db_query_timeout_s
    return TelemetryConsumer(
        wiring.kafka,
        ProcessTelemetryBatch(
            history=PostgresTelemetryHistory(wiring.pool, timeout_s),
            # One unit of work per user: it does not allow re-entry (the sweeper has its own).
            uow=PostgresUnitOfWork(wiring.pool, timeout_s, tracking.mapper),
            zone_locator=PostgisZoneLocator(wiring.pool, timeout_s),
            config=tracking.config,
            policies=[tracking.policy],
        ),
        KafkaDeadLetterQueue(
            wiring.producer, settings.kafka_topic_dlq, settings.kafka_publish_timeout_s
        ),
        ConsumerConfig(
            max_records=settings.consumer_max_records,
            timeout_ms=settings.consumer_timeout_ms,
            retry_backoff=BackoffPolicy(settings.db_retry_base_s, settings.db_retry_max_s),
            paused_reminder_s=settings.consumer_paused_reminder_s,
            conflict_retries=settings.consumer_conflict_retries,
            on_batch_stored=signals.wake_relay.set,
        ),
        signals.stop,
    )


def _build_sweep_loop(
    settings: ProcessorSettings, wiring: _Wiring, tracking: _Tracking, stop: asyncio.Event
) -> SweepLoop:
    sweep = SweepVehicleStates(
        uow=PostgresUnitOfWork(wiring.pool, settings.db_query_timeout_s, tracking.mapper),
        clock=ServerClock(SystemClock()),
        config=tracking.config,
        policies=[tracking.policy],
    )
    return SweepLoop(
        sweep,
        settings.sweep_interval_s,
        BackoffPolicy(settings.db_retry_base_s, settings.db_retry_max_s),
        stop,
    )


def _build_relay_loop(
    settings: ProcessorSettings, wiring: _Wiring, signals: _Signals
) -> OutboxLoop:
    relay = OutboxRelay(
        wiring.pool,
        wiring.producer,
        OutboxRelayConfig(
            batch_size=settings.outbox_batch,
            publish_timeout_s=settings.kafka_publish_timeout_s,
            query_timeout_s=settings.db_query_timeout_s,
            retention=timedelta(hours=settings.outbox_retention_hours),
            stale_after=timedelta(minutes=settings.outbox_stale_after_minutes),
            purge_batch=settings.outbox_purge_batch,
            purge_max_rows=settings.outbox_purge_max_rows,
        ),
    )
    config = OutboxLoopConfig(
        interval_s=settings.outbox_relay_interval_s,
        purge_interval_s=settings.outbox_purge_interval_s,
        backoff=BackoffPolicy(settings.db_retry_base_s, settings.db_retry_max_s),
    )
    return OutboxLoop(relay, config, signals.wake_relay, signals.stop)


def _log_if_crashed(name: str, task: asyncio.Task[None]) -> None:
    """An error nobody classified (a bug): record it; the health check and shutdown follow."""
    if task.cancelled() or task.exception() is None:
        return
    log_event(
        logger,
        "background_task_failed",
        level=logging.ERROR,
        task=name,
        error_type=type(task.exception()).__name__,
    )


async def _finish_workers(workers: _Workers, timeout_s: float) -> list[BaseException | None]:
    """Wait for the three tasks to end by themselves; cancel what is still running at the limit.

    What a cancelled task was doing is not lost: the consumer did not commit its batch (it is read
    again and the history absorbs it), the sweeper rolls back and the relay left its rows pending.
    Returns the error of each task, in the order consumer, sweeper, relay.
    """
    _, running = await asyncio.wait(workers.all(), timeout=timeout_s)
    for task in running:
        task.cancel()
    if running:
        log_event(logger, "shutdown_workers_cancelled", level=logging.ERROR, workers=len(running))
        await asyncio.wait(running)
    return [None if task.cancelled() else task.exception() for task in workers.all()]


async def _stop_workers(
    settings: ProcessorSettings,
    workers: _Workers,
    relay_loop: _Flushable,
    deadline: ShutdownDeadline,
) -> BaseException | None:
    """Finish the batch, the sweep and the relay pass, then publish one last time.

    The last publication comes after the consumer ended: a batch it was still storing when the
    stop arrived registers events too, and they go out now instead of at the next start. Returns
    the first error of a worker.
    """
    failures = await _finish_workers(
        workers, deadline.remaining(settings.shutdown_workers_timeout_s)
    )
    await relay_loop.flush(deadline.remaining(settings.shutdown_publish_timeout_s))
    return next((failure for failure in failures if failure is not None), None)


async def _serve(
    settings: ProcessorSettings,
    stop: asyncio.Event,
    wiring: _Wiring,
    deadline: ShutdownDeadline,
) -> None:
    tracking = _tracking(settings)
    signals = _Signals(stop, asyncio.Event())
    consumer = _build_consumer(settings, wiring, tracking, signals)
    sweep_loop = _build_sweep_loop(settings, wiring, tracking, stop)
    relay_loop = _build_relay_loop(settings, wiring, signals)
    tasks = {
        "consumer": asyncio.create_task(consumer.run()),
        "sweeper": asyncio.create_task(sweep_loop.run()),
        "relay": asyncio.create_task(relay_loop.run()),
    }
    for name, task in tasks.items():
        task.add_done_callback(functools.partial(_log_if_crashed, name))
    health = _HealthServer(
        uvicorn.Config(
            create_health_app(
                lambda: not tasks["consumer"].done(),
                consumer.paused_partitions,
                WorkerFailureWatch(
                    settings.worker_failure_threshold,
                    {
                        "sweeper": lambda: sweep_loop.consecutive_failures,
                        "relay": lambda: relay_loop.consecutive_failures,
                    },
                ),
                {
                    "sweeper": functools.partial(_is_running, tasks["sweeper"]),
                    "relay": functools.partial(_is_running, tasks["relay"]),
                },
                lambda: relay_loop.quarantined_rows,
            ),
            host=settings.health_host,
            port=settings.health_port,
            log_config=None,
        )
    )
    health_task = asyncio.create_task(health.serve())
    stop_task = asyncio.create_task(stop.wait())
    log_event(logger, "processor_started")
    try:
        await asyncio.wait({*tasks.values(), stop_task}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        deadline.begin()  # the count starts here: the signal, or a task dying on its own
        stop.set()
        stop_task.cancel()
        failure = await _stop_workers(
            settings,
            _Workers(tasks["consumer"], tasks["sweeper"], tasks["relay"]),
            relay_loop,
            deadline,
        )
        health.should_exit = True
        await _close_within("health-server", lambda: health_task, settings, deadline)
        log_event(logger, "processor_stopped")
    if failure is not None:
        raise failure


def _is_running(task: asyncio.Task[None]) -> bool:
    return not task.done()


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
