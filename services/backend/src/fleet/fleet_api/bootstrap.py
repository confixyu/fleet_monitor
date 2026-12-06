"""Composition root of `fleet_api`: the only place that instantiates adapters (ADR-018)."""

import asyncio
import contextlib
import logging
import ssl
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

import asyncpg
from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError, UnknownTopicOrPartitionError
from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.fleet_api.application.live_fleet_feed import LiveFleetFeed
from fleet.fleet_api.application.use_cases.list_open_alerts import ListOpenAlerts
from fleet.fleet_api.application.use_cases.list_stopped_vehicles import ListStoppedVehicles
from fleet.fleet_api.application.use_cases.list_vehicles import ListVehicles
from fleet.fleet_api.application.use_cases.login import Login
from fleet.fleet_api.infrastructure.argon2_password_hasher import Argon2PasswordHasher
from fleet.fleet_api.infrastructure.postgres_fleet_read_repository import (
    PostgresFleetReadRepository,
)
from fleet.fleet_api.infrastructure.postgres_operator_repository import (
    PostgresOperatorRepository,
)
from fleet.fleet_api.infrastructure.session_token_issuer import EdDsaSessionIssuer
from fleet.fleet_api.interfaces.http.app import create_app
from fleet.fleet_api.interfaces.http.dependencies import FleetApiDependencies, HttpConfig
from fleet.fleet_api.interfaces.http.login_rate_limiter import LoginRateLimiter
from fleet.fleet_api.interfaces.kafka.feed_consumer import (
    ALERT_KIND,
    STATE_KIND,
    FeedConsumer,
    FeedConsumerConfig,
)
from fleet.shared.clock import SystemClock
from fleet.shared.config import FleetApiSettings, load_fleet_api_settings
from fleet.shared.logging import configure_logging, log_event
from fleet.shared.resilience import BackoffPolicy, retry_with_backoff
from fleet.shared.security import SessionTokenIssuer, SessionTokenVerifier
from fleet.shared.shutdown import ShutdownDeadline

SERVICE_NAME = "fleet_api"
DEFAULT_SASL_MECHANISM = "PLAIN"  # aiokafka validates it even when the protocol has no SASL
SECONDS_PER_HOUR = 3600
logger = logging.getLogger(__name__)
# Errors of a database or broker that is not accepting connections yet.
_STARTUP_RETRYABLE = (
    OSError,
    TimeoutError,
    KafkaError,
    asyncpg.PostgresError,
    asyncpg.InterfaceError,
)


def _read_secret(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").rstrip("\r\n")


async def _with_startup_retries[T](
    name: str, operation: Callable[[], Awaitable[T]], settings: FleetApiSettings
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


async def _create_pool(settings: FleetApiSettings) -> asyncpg.Pool:
    password = await asyncio.to_thread(_read_secret, settings.fleet_api_db_password_file)
    pool = await asyncpg.create_pool(
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        user=settings.fleet_api_db_user,
        password=password,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        command_timeout=settings.db_query_timeout_s,
    )
    if pool is None:  # asyncpg's stubs allow it; create_pool only returns a pool
        raise RuntimeError("could not create the database pool")
    return pool


def _build_kafka_consumer(settings: FleetApiSettings, group_id: str) -> AIOKafkaConsumer:
    uses_tls = "SSL" in settings.kafka_security_protocol
    return AIOKafkaConsumer(
        settings.kafka_topic_state_changed,
        settings.kafka_topic_alerts,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=group_id,
        enable_auto_commit=False,  # the feed is ephemeral: nothing is ever committed
        auto_offset_reset="latest",
        security_protocol=settings.kafka_security_protocol,
        sasl_mechanism=settings.kafka_sasl_mechanism or DEFAULT_SASL_MECHANISM,
        ssl_context=ssl.create_default_context() if uses_tls else None,
    )


def _require_topics(kafka: AIOKafkaConsumer, topics: list[str]) -> None:
    """A topic that does not exist (yet) leaves the consumer silently idle: fail the attempt.

    The startup retries cover a `kafka-init` that has not created it yet.
    """
    missing = [topic for topic in topics if not kafka.partitions_for_topic(topic)]
    if missing:
        log_event(logger, "startup_topics_missing", level=logging.WARNING, topics=missing)
        raise UnknownTopicOrPartitionError(", ".join(missing))


async def _start_kafka_consumer(settings: FleetApiSettings, group_id: str) -> AIOKafkaConsumer:
    kafka = _build_kafka_consumer(settings, group_id)
    try:
        await kafka.start()
        _require_topics(kafka, [settings.kafka_topic_state_changed, settings.kafka_topic_alerts])
    except BaseException:
        await kafka.stop()  # releases the half-open client before the next attempt
        raise
    return kafka


async def _close_within(
    name: str,
    close: Callable[[], Awaitable[None]],
    settings: FleetApiSettings,
    deadline: ShutdownDeadline,
) -> None:
    """Close a resource, giving up at its own cap or at the shutdown deadline, whichever first."""
    try:
        async with asyncio.timeout(deadline.remaining(settings.shutdown_close_timeout_s)):
            await close()
    except TimeoutError:
        log_event(logger, "shutdown_close_timed_out", level=logging.ERROR, resource=name)


async def _stop_consumer(
    task: asyncio.Task[None],
    stop: asyncio.Event,
    settings: FleetApiSettings,
    deadline: ShutdownDeadline,
) -> None:
    """Ask the loop to end; if it does not within its cap, cancel it."""
    stop.set()
    try:
        async with asyncio.timeout(deadline.remaining(settings.shutdown_close_timeout_s)):
            await asyncio.shield(task)
    except TimeoutError:
        task.cancel()
        log_event(logger, "shutdown_close_timed_out", level=logging.ERROR, resource="feed-consumer")
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - the death was already logged when it happened
        return
    finally:
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


def _log_consumer_death(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        log_event(
            logger, "feed_consumer_died", level=logging.CRITICAL, error_type=type(error).__name__
        )


def _build_feed(settings: FleetApiSettings) -> LiveFleetFeed:
    return LiveFleetFeed(
        SystemClock(),
        settings.stream_window_s,
        settings.stream_remembered_ids,
        settings.stream_max_alerts,
    )


def _build_session_issuer(settings: FleetApiSettings) -> EdDsaSessionIssuer:
    private_key = Path(settings.session_jwt_private_key_path).read_bytes()
    ttl = timedelta(hours=settings.operator_session_hours)
    return EdDsaSessionIssuer(
        SessionTokenIssuer(
            private_key, settings.jwt_issuer, settings.session_jwt_audience, ttl, SystemClock()
        )
    )


def _build_dependencies(
    settings: FleetApiSettings,
    pool: asyncpg.Pool,
    feed: LiveFleetFeed,
    is_feed_alive: Callable[[], bool],
) -> FleetApiDependencies:
    reader = PostgresFleetReadRepository(pool, settings.db_query_timeout_s)
    operators = PostgresOperatorRepository(pool, settings.db_query_timeout_s)
    public_key = Path(settings.session_jwt_public_key_path).read_bytes()
    clock = SystemClock()
    return FleetApiDependencies(
        login=Login(operators, Argon2PasswordHasher(), _build_session_issuer(settings)),
        list_vehicles=ListVehicles(reader),
        list_open_alerts=ListOpenAlerts(reader),
        list_stopped_vehicles=ListStoppedVehicles(reader, clock),
        feed=feed,
        session_verifier=SessionTokenVerifier(
            public_key, settings.jwt_issuer, settings.session_jwt_audience
        ),
        login_limiter=LoginRateLimiter(
            clock, settings.login_attempts_per_minute, settings.login_window_s
        ),
        clock=clock,
        is_feed_alive=is_feed_alive,
    )


def _http_config(settings: FleetApiSettings) -> HttpConfig:
    return HttpConfig(
        max_body_bytes=settings.max_body_bytes,
        allowed_origin=settings.allowed_origin,
        session_max_age_s=int(settings.operator_session_hours * SECONDS_PER_HOUR),
        heartbeat_s=settings.stream_heartbeat_s,
        snapshot_alerts=settings.stream_max_alerts,
        trust_forwarded_for=settings.trust_forwarded_for,
    )


def build_app(settings: FleetApiSettings) -> ASGIApp:
    """Wire the service. The pool and the consumer open and close with the lifespan."""
    # One group per process: every instance reads every event (design decision 3).
    group_id = f"{settings.kafka_group_prefix}-{uuid.uuid4()}"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        deadline = ShutdownDeadline(settings.shutdown_deadline_s)
        async with contextlib.AsyncExitStack() as resources:  # closes in reverse order
            pool = await _with_startup_retries("database", lambda: _create_pool(settings), settings)
            resources.push_async_callback(
                _close_within, "database-pool", pool.close, settings, deadline
            )
            kafka = await _with_startup_retries(
                "kafka", lambda: _start_kafka_consumer(settings, group_id), settings
            )
            resources.push_async_callback(
                _close_within, "kafka-consumer", kafka.stop, settings, deadline
            )
            feed = _build_feed(settings)
            stop = asyncio.Event()
            consumer = FeedConsumer(
                kafka,
                feed,
                {
                    settings.kafka_topic_state_changed: STATE_KIND,
                    settings.kafka_topic_alerts: ALERT_KIND,
                },
                FeedConsumerConfig(
                    settings.consumer_max_records,
                    settings.consumer_timeout_ms,
                    BackoffPolicy(settings.consumer_retry_base_s, settings.consumer_retry_max_s),
                ),
                stop,
            )
            await consumer.pin_to_latest()
            task = asyncio.create_task(consumer.run(), name="feed-consumer")
            task.add_done_callback(_log_consumer_death)
            resources.push_async_callback(_stop_consumer, task, stop, settings, deadline)
            app.state.deps = _build_dependencies(settings, pool, feed, lambda: not task.done())
            log_event(logger, "fleet_api_ready", group_id=group_id)
            try:
                yield
            finally:
                deadline.begin()  # the count starts at the stop signal

    return create_app(_http_config(settings), lifespan=lifespan)


def create_production_app() -> ASGIApp:
    """Entry point for `uvicorn fleet.fleet_api.bootstrap:create_production_app --factory`."""
    settings = load_fleet_api_settings()
    configure_logging(SERVICE_NAME, settings.log_level)
    return build_app(settings)
