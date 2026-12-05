"""Typed settings. The environment is read here and nowhere else (DI5)."""

import os
from collections.abc import Mapping

from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


class ConfigurationError(Exception):
    """Raised when required settings are missing or invalid."""


class _EnvSettings(BaseSettings):
    """Base class: values come only from the mapping handed to the constructor."""

    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # The process environment is read once by `_load`, not by pydantic-settings.
        return (init_settings,)


class IngestionSettings(_EnvSettings):
    """Settings of the `ingestion` process."""

    kafka_bootstrap_servers: str
    kafka_security_protocol: str = "PLAINTEXT"
    kafka_sasl_mechanism: str = ""
    kafka_topic_telemetry_raw: str = "telemetry.raw.v1"
    kafka_publish_timeout_s: float = 5.0
    kafka_compression_type: str = "gzip"
    # Startup waits this long for the broker (retrying with backoff), then the process exits.
    kafka_startup_timeout_s: float = 60.0
    kafka_startup_backoff_base_s: float = 0.5
    kafka_startup_backoff_max_s: float = 5.0
    device_jwt_public_key_path: str
    jwt_issuer: str
    device_jwt_audience: str = "fleet-ingestion"
    max_body_bytes: int = 1_048_576
    # Deadline for reading the whole request body (slow-loris guard).
    body_read_timeout_s: float = 10.0
    publish_retry_after_s: int = 5
    log_level: str = "INFO"


class ProcessorSettings(_EnvSettings):
    """Settings of the `processor` process."""

    kafka_bootstrap_servers: str
    kafka_security_protocol: str = "PLAINTEXT"
    kafka_sasl_mechanism: str = ""
    kafka_topic_telemetry_raw: str = "telemetry.raw.v1"
    kafka_consumer_group: str = "processor"
    consumer_max_records: int = 500
    consumer_timeout_ms: int = 200
    db_host: str
    db_port: int = 5432
    db_name: str
    processor_db_user: str = "processor_rw"
    processor_db_password_file: str
    # One batch in flight per instance plus the health check (design decision 12).
    db_pool_min_size: int = 2
    db_pool_max_size: int = 4
    db_query_timeout_s: float = 10.0
    # Backoff while the database is down (design decision 6).
    db_retry_base_s: float = 1.0
    db_retry_max_s: float = 30.0
    # Group membership timings (AUD-001). Worst case between two `getmany` calls is one attempt
    # to store a batch: pool acquire (10 s) + statement (10 s) = 20 s; while the database is down
    # the loop keeps polling, so this is the only silent stretch. 60 s = 3x that worst case
    # (aiokafka's 300 s default would hide a stuck loop for 5 minutes).
    kafka_max_poll_interval_ms: int = 60_000
    # aiokafka heartbeats are tasks of the same event loop, sent every 3 s (its default). 30 s is
    # ten heartbeats, so a long garbage collection or a slow tick never evicts the member, and it
    # sits inside the broker's allowed range (6 s to 30 min by default).
    kafka_session_timeout_ms: int = 30_000
    # A JoinGroup request may legitimately wait for the whole rebalance, which aiokafka bounds
    # with the session timeout (30 s); 40 s is that plus 10 s of margin (aiokafka's default).
    kafka_request_timeout_ms: int = 40_000
    # A partition paused by a bad message is logged again at this interval (RNF-11): a minute is
    # frequent enough to be seen in a day of logs and rare enough not to flood them.
    consumer_paused_reminder_s: float = 60.0
    # Startup: how long to wait for the database and Kafka before giving up and exiting, with the
    # backoff ceiling between attempts. 60 s covers a cold database (TimescaleDB takes ~20 s) and
    # a Kafka broker still electing its controller; after it, Compose's restart policy takes over.
    startup_timeout_s: float = 60.0
    startup_retry_base_s: float = 1.0
    startup_retry_max_s: float = 5.0
    health_host: str = "127.0.0.1"
    health_port: int = 8000
    log_level: str = "INFO"


def _load[S: _EnvSettings](settings_cls: type[S], environ: Mapping[str, str]) -> S:
    fields = settings_cls.model_fields
    values = {k.lower(): v for k, v in environ.items() if k.lower() in fields}
    try:
        return settings_cls(**values)
    except ValidationError as exc:
        # Report variable names and error kinds only; never echo values (they may be secrets).
        problems = sorted(
            f"{str(err['loc'][0]).upper()} ({err['type']})" for err in exc.errors() if err["loc"]
        )
        raise ConfigurationError(
            "invalid or missing configuration: " + ", ".join(problems)
        ) from None


def load_ingestion_settings(environ: Mapping[str, str] | None = None) -> IngestionSettings:
    """Load ingestion settings from `environ` (defaults to the process environment)."""
    return _load(IngestionSettings, os.environ if environ is None else environ)


def load_processor_settings(environ: Mapping[str, str] | None = None) -> ProcessorSettings:
    """Load processor settings from `environ` (defaults to the process environment)."""
    return _load(ProcessorSettings, os.environ if environ is None else environ)
