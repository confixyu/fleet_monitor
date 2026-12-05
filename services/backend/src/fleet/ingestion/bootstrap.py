"""Composition root of `ingestion`: the only place that instantiates adapters (ADR-018)."""

import asyncio
import logging
import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from aiokafka import AIOKafkaProducer
from fastapi import FastAPI
from starlette.types import ASGIApp

from fleet.ingestion.application.use_cases.accept_telemetry_batch import AcceptTelemetryBatch
from fleet.ingestion.domain.validation import PointValidationPolicy
from fleet.ingestion.infrastructure.kafka_publisher import KafkaEventPublisher
from fleet.ingestion.infrastructure.producer_startup import start_with_retry
from fleet.ingestion.infrastructure.telemetry_point_mapper import TelemetryPointMapper
from fleet.ingestion.interfaces.http.app import HttpConfig, create_app
from fleet.ingestion.interfaces.http.dependencies import IngestionDependencies
from fleet.shared.clock import SystemClock
from fleet.shared.config import IngestionSettings, load_ingestion_settings
from fleet.shared.logging import configure_logging, log_event
from fleet.shared.resilience import BackoffPolicy
from fleet.shared.security import DeviceTokenVerifier

SERVICE_NAME = "ingestion"
PRODUCER_STOP_TIMEOUT_S = 10.0
logger = logging.getLogger(__name__)
# RF-02: tolerance for device clock skew and the offline window of the mobile app.
FUTURE_TOLERANCE = timedelta(minutes=5)
OFFLINE_WINDOW = timedelta(hours=24)
DEFAULT_SASL_MECHANISM = "PLAIN"  # aiokafka validates it even when the protocol has no SASL


def _build_producer(settings: IngestionSettings) -> AIOKafkaProducer:
    uses_tls = "SSL" in settings.kafka_security_protocol
    return AIOKafkaProducer(
        bootstrap_servers=settings.kafka_bootstrap_servers,
        acks="all",
        enable_idempotence=True,
        compression_type=settings.kafka_compression_type,
        security_protocol=settings.kafka_security_protocol,
        sasl_mechanism=settings.kafka_sasl_mechanism or DEFAULT_SASL_MECHANISM,
        ssl_context=ssl.create_default_context() if uses_tls else None,
    )


def build_app(settings: IngestionSettings) -> ASGIApp:
    """Wire the service. The producer opens and closes with the application lifespan."""
    public_key = Path(settings.device_jwt_public_key_path).read_bytes()
    verifier = DeviceTokenVerifier(
        public_key, issuer=settings.jwt_issuer, audience=settings.device_jwt_audience
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        producer = await start_with_retry(
            lambda: _build_producer(settings),
            settings.kafka_startup_timeout_s,
            BackoffPolicy(
                settings.kafka_startup_backoff_base_s, settings.kafka_startup_backoff_max_s
            ),
        )
        try:
            publisher = KafkaEventPublisher(
                producer,
                TelemetryPointMapper(),
                settings.kafka_topic_telemetry_raw,
                settings.kafka_publish_timeout_s,
            )
            policy = PointValidationPolicy(FUTURE_TOLERANCE, OFFLINE_WINDOW)
            app.state.deps = IngestionDependencies(
                accept_batch=AcceptTelemetryBatch(publisher, SystemClock(), policy),
                token_verifier=verifier,
            )
            yield
        finally:
            try:
                # With the broker gone, stop() cannot flush: bound it so shutdown never hangs.
                await asyncio.wait_for(producer.stop(), PRODUCER_STOP_TIMEOUT_S)
            except TimeoutError:
                log_event(logger, "producer_stop_timeout", level=logging.WARNING)

    config = HttpConfig(
        max_body_bytes=settings.max_body_bytes,
        publish_retry_after_s=settings.publish_retry_after_s,
        body_read_timeout_s=settings.body_read_timeout_s,
    )
    return create_app(config, lifespan=lifespan)


def create_production_app() -> ASGIApp:
    """Entry point for `uvicorn fleet.ingestion.bootstrap:create_production_app --factory`."""
    settings = load_ingestion_settings()
    configure_logging(SERVICE_NAME, settings.log_level)
    return build_app(settings)
