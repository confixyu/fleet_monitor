"""Typed settings. The environment is read here and nowhere else (DI5)."""

import os
from collections.abc import Mapping
from typing import Self

from pydantic import SecretStr, ValidationError, model_validator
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
    kafka_topic_state_changed: str = "vehicle.state-changed.v1"
    kafka_topic_alerts: str = "alerts.v1"
    kafka_topic_dlq: str = "telemetry.raw.dlq.v1"
    # Wait for the broker to confirm a message of the outbox relay or of the dead-letter queue.
    kafka_publish_timeout_s: float = 5.0
    consumer_max_records: int = 500
    consumer_timeout_ms: int = 200
    db_host: str
    db_port: int = 5432
    db_name: str
    processor_db_user: str = "processor_rw"
    processor_db_password_file: str
    # Connections held at the same time (AUD-001), one task each:
    #   consumer: the unit of work (1) + the zone locator, which takes its own (1) = 2
    #   sweeper:  the unit of work (1); it is counted like the consumer (2) so that a zone
    #             lookup added to the sweep cannot starve it = 2
    #   relay:    one connection kept for the advisory lock while it drains = 1
    # 2 + 2 + 1 = 5; the sixth is headroom so that replacing a connection dropped by the server
    # does not make a task wait for the 10 s acquire timeout. A smaller pool would let the
    # consumer and the sweeper block each other: the consumer waits for the locator's connection
    # while the sweeper holds the last one.
    db_pool_min_size: int = 2
    db_pool_max_size: int = 6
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
    # Stop detection (stream-processing.md section 9). `STOP_ALERT_MINUTES=2` is the demo value.
    stop_speed_kmh: float = 3.0
    stop_radius_m: float = 30.0
    stop_min_seconds: float = 60.0
    stop_exit_speed_kmh: float = 5.0
    stop_exit_radius_m: float = 50.0
    stop_alert_minutes: float = 20.0
    offline_after_minutes: float = 5.0
    live_threshold_s: float = 120.0
    sweep_interval_s: float = 30.0
    # Cycles failed in a row after which `/health` reports a periodic loop as failing. The sweeper
    # waits 30 s between cycles, so 10 are about 5 minutes (a little more with the backoff):
    # enough to ride out a database restart, short enough for a person to hear of a dead loop.
    worker_failure_threshold: int = 10
    # Outbox (design decisions 6 and 11). The relay drains `outbox_batch` rows per pass without
    # waiting while there are more, and rests `outbox_relay_interval_s` when it is caught up.
    outbox_relay_interval_s: float = 1.0
    outbox_batch: int = 500
    # Retention of published rows (AUD-001). A published row is only evidence: Kafka keeps the
    # event (3 days the state changes, 30 the alerts). Worst case, one event per point at
    # 1.000 points/s = 86,4 M rows/day x ~500 B = ~43 GB a day, which a local volume cannot hold;
    # 6 hours bound the worst case at 21,6 M rows (~11 GB) and, with the realistic rate (a state
    # change every ~100 points), at ~0,2 M rows (~110 MB). Enough to find out why an event is
    # missing the same working day.
    outbox_retention_hours: float = 6.0
    outbox_stale_after_minutes: float = 5.0  # pending for longer than this is logged as an error
    # Purge every minute in batches (AUD-001). The worst case generates 1.000 rows/s = 60.000 per
    # pass. One `DELETE` of 3,6 M rows (a backlog published after one hour of Kafka outage, which
    # ages out together) takes minutes at ~50.000 rows/s and exceeds the 10 s query timeout, so
    # it would fail forever. A batch of 10.000 takes ~0,2 s. Up to 100.000 rows per pass (10
    # batches, ~2 s) is 1,7x the worst-case rate: the purge catches up, and the pass never holds
    # the relay's connection for long.
    outbox_purge_interval_s: float = 60.0
    outbox_purge_batch: int = 10_000
    outbox_purge_max_rows: int = 100_000
    # A unique or foreign key violation of the state is retried this many times before the
    # partition is paused: a race (a new vehicle created by two consumers during a rebalance)
    # resolves at the first retry, while a real conflict will not resolve with any.
    consumer_conflict_retries: int = 5
    # Shutdown (AUD-001). One deadline counted from the stop signal covers everything; Compose waits
    # 50 s (`stop_grace_period`) before SIGKILL. Worst case, step by step, each at its own cap:
    #   workers (the consumer finishes its batch: acquire 10 s + statement 10 s; the sweeper and
    #   the relay finish theirs at the same time, so the longest counts) ...... 20 s
    #   last publication of the outbox, after the consumer ended (shorter than the 5 s of a normal
    #   one: it is the last chance and not worth losing the rest) ............... 3 s
    #   four closures of 5 s at most (health server, consumer, producer, pool) .. 20 s
    #   = 43 s in the pathological case; 8 s or less when everything answers.
    # The deadline (45 s) is the safety net over that sum: a step that starts late gets only what
    # is left. The 5 s between it and `stop_grace_period` are for the interpreter to exit.
    shutdown_workers_timeout_s: float = 20.0
    shutdown_publish_timeout_s: float = 3.0
    shutdown_close_timeout_s: float = 5.0
    shutdown_deadline_s: float = 45.0
    health_host: str = "127.0.0.1"
    health_port: int = 8000
    log_level: str = "INFO"


class FleetApiSettings(_EnvSettings):
    """Settings of the `fleet_api` process."""

    kafka_bootstrap_servers: str
    kafka_security_protocol: str = "PLAINTEXT"
    kafka_sasl_mechanism: str = ""
    kafka_topic_state_changed: str = "vehicle.state-changed.v1"
    kafka_topic_alerts: str = "alerts.v1"
    # The consumer group is `<prefix>-<uuid of the process>`: every instance reads everything and
    # commits nothing (the feed is an ephemeral projection; the snapshot covers what was missed).
    kafka_group_prefix: str = "fleet-api"
    # Startup waits this long for the database and Kafka (retrying with backoff), then exits and
    # Compose's restart policy takes over (a cold TimescaleDB takes ~20 s).
    startup_timeout_s: float = 60.0
    startup_retry_base_s: float = 1.0
    startup_retry_max_s: float = 5.0
    # Poll: up to 500 records or 500 ms. At 1.000 changes/s that is two polls a second.
    consumer_max_records: int = 500
    consumer_timeout_ms: int = 500
    consumer_retry_base_s: float = 1.0
    consumer_retry_max_s: float = 30.0
    db_host: str
    db_port: int = 5432
    db_name: str
    fleet_api_db_user: str = "fleet_api"
    fleet_api_db_password_file: str
    # Every query holds a connection only while it runs (a login, a list, the snapshot of a new
    # stream). 5 covers a handful of operators with the 5 login attempts a minute per IP, with
    # room for the snapshot of each reconnect; the role's `statement_timeout` is 5 s.
    db_pool_min_size: int = 1
    db_pool_max_size: int = 5
    db_query_timeout_s: float = 10.0
    session_jwt_private_key_path: str
    session_jwt_public_key_path: str
    jwt_issuer: str
    session_jwt_audience: str = "fleet-dashboard"
    operator_session_hours: float = 8.0
    # Exact origin of the dashboard: the only one accepted for login and logout (B7).
    allowed_origin: str
    # Login: 5 attempts per minute and IP (ADR-017 section 5), in memory.
    login_attempts_per_minute: int = 5
    login_window_s: float = 60.0
    # Request bodies are tiny (a login); 1 MB is the project-wide limit (SECURITY.md).
    max_body_bytes: int = 1_048_576
    # Live stream (design decision 3). One batch of vehicles per second and connection; an
    # alert queue holds at most `stream_max_alerts` per connection (`GET /v1/alerts` caps at 200).
    stream_window_s: float = 1.0
    stream_heartbeat_s: float = 15.0
    stream_max_alerts: int = 200
    # 100.000 ids of 16 bytes (about 10 MB with the dictionary overhead): minutes of events at the
    # peak rate of 1.000 changes/s, more than any redelivery after a consumer error.
    stream_remembered_ids: int = 100_000
    # Shutdown, counted from the stop signal: the consumer finishes its poll (at most
    # `consumer_timeout_ms` = 0,5 s) and then the consumer client and the pool are closed, each
    # capped at `shutdown_close_timeout_s`. 3 x 5 s = 15 s worst case, under the 30 s Compose
    # gives before SIGKILL; the deadline (10 s) is the safety net over it.
    shutdown_close_timeout_s: float = 5.0
    shutdown_deadline_s: float = 10.0
    # Set only behind the dashboard's nginx, which overwrites `X-Forwarded-For` (a client that
    # reaches the service directly could forge it and skip the login limit).
    trust_forwarded_for: bool = False
    log_level: str = "INFO"


class AgentSettings(_EnvSettings):
    """Settings of the `agent` process."""

    fleet_api_url: str
    # The agent only verifies sessions (public key); it never holds the private one.
    session_jwt_public_key_path: str
    jwt_issuer: str
    session_jwt_audience: str = "fleet-dashboard"
    # Exact origin of the dashboard: the only one accepted for a question.
    allowed_origin: str
    # The model comes only from here (RNF-10). An empty model, or an empty key for the chosen
    # provider, leaves the service up but unable to answer: `/v1/chat` reports
    # `assistant_unavailable` and `/health` is degraded. Only the chosen provider's key is used.
    llm_provider: str = "openai"
    llm_model: str = ""
    llm_timeout_s: float = 20.0
    llm_max_output_tokens: int = 1024
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    # Limits of a question (control A3). Steps: model calls. The deadline (30 s) holds the worst
    # honest case: 3 model calls of ~5 s plus 2 tool rounds of up to 5 s each.
    agent_max_steps: int = 6
    agent_deadline_s: float = 30.0
    agent_tool_timeout_s: float = 5.0
    # Tool calls run per model reply; the rest are refused (control A3).
    agent_max_tools_per_step: int = 4
    agent_questions_per_minute: int = 10
    agent_question_window_s: float = 60.0
    # agent -> fleet-api: one attempt may take 3 s; a retry only happens inside the 5 s of the
    # tool (`agent_tool_timeout_s`), and backs off 0,2 s to 0,5 s with jitter.
    fleet_api_timeout_s: float = 3.0
    fleet_api_retry_base_s: float = 0.2
    fleet_api_retry_max_s: float = 0.5
    # Circuit breakers (agent -> fleet-api and agent -> LLM): 5 failures in a row open them, one
    # probe after 30 s. With 3 s timeouts, the worst case before one opens is ~15 s of slow
    # questions; after that every question degrades in well under a second.
    breaker_failure_threshold: int = 5
    breaker_reset_s: float = 30.0
    # Glossary values of the prompt: the same variables the `processor` uses.
    stop_alert_minutes: float = 20.0
    offline_after_minutes: float = 5.0
    # Questions are tiny (1.000 characters); 1 MB is the project-wide limit (SECURITY.md).
    max_body_bytes: int = 1_048_576
    # Shutdown: only the HTTP client has to be closed, which takes milliseconds.
    shutdown_close_timeout_s: float = 5.0
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _llm_timeout_fits_the_deadline(self) -> Self:
        if self.llm_timeout_s >= self.agent_deadline_s:
            raise ValueError("LLM_TIMEOUT_S must be below AGENT_DEADLINE_S")
        return self


def _rule(message: str) -> str:
    return message.removeprefix("Value error, ")


def _load[S: _EnvSettings](settings_cls: type[S], environ: Mapping[str, str]) -> S:
    fields = settings_cls.model_fields
    values = {k.lower(): v for k, v in environ.items() if k.lower() in fields}
    try:
        return settings_cls(**values)
    except ValidationError as exc:
        # Report variable names and error kinds only; never echo values (they may be secrets).
        # A rule across fields has no variable; its message is ours and holds no value.
        problems = sorted(
            f"{str(err['loc'][0]).upper()} ({err['type']})" if err["loc"] else _rule(err["msg"])
            for err in exc.errors()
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


def load_fleet_api_settings(environ: Mapping[str, str] | None = None) -> FleetApiSettings:
    """Load fleet_api settings from `environ` (defaults to the process environment)."""
    return _load(FleetApiSettings, os.environ if environ is None else environ)


def load_agent_settings(environ: Mapping[str, str] | None = None) -> AgentSettings:
    """Load agent settings from `environ` (defaults to the process environment)."""
    return _load(AgentSettings, os.environ if environ is None else environ)
