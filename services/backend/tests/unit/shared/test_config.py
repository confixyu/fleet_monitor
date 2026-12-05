"""Settings are read once from the environment and returned as typed values."""

import re
from pathlib import Path

import pytest

from fleet.shared.config import (
    ConfigurationError,
    IngestionSettings,
    load_fleet_api_settings,
    load_ingestion_settings,
    load_processor_settings,
)

REQUIRED = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
    "DEVICE_JWT_PUBLIC_KEY_PATH": "/run/secrets/device_signing_public.pem",
    "JWT_ISSUER": "fleet-monitor",
}


@pytest.mark.unit
def test_defaults_are_applied_to_optional_values() -> None:
    settings = load_ingestion_settings(REQUIRED)

    assert isinstance(settings, IngestionSettings)
    assert settings.kafka_bootstrap_servers == "kafka:9092"
    assert settings.kafka_security_protocol == "PLAINTEXT"
    assert settings.kafka_sasl_mechanism == ""
    assert settings.kafka_publish_timeout_s == 5.0
    assert settings.max_body_bytes == 1_048_576
    assert settings.kafka_topic_telemetry_raw == "telemetry.raw.v1"
    assert settings.kafka_startup_timeout_s == 60.0
    assert settings.body_read_timeout_s == 10.0


@pytest.mark.unit
def test_values_are_typed_and_override_defaults() -> None:
    settings = load_ingestion_settings(
        {**REQUIRED, "KAFKA_PUBLISH_TIMEOUT_S": "2.5", "MAX_BODY_BYTES": "1000"}
    )

    assert settings.kafka_publish_timeout_s == 2.5
    assert settings.max_body_bytes == 1000


@pytest.mark.unit
def test_missing_required_variable_names_the_variable() -> None:
    env = {k: v for k, v in REQUIRED.items() if k != "JWT_ISSUER"}

    with pytest.raises(ConfigurationError, match="JWT_ISSUER"):
        load_ingestion_settings(env)


@pytest.mark.unit
def test_invalid_value_is_reported_without_echoing_it() -> None:
    with pytest.raises(ConfigurationError, match="MAX_BODY_BYTES"):
        load_ingestion_settings({**REQUIRED, "MAX_BODY_BYTES": "not-a-number"})


@pytest.mark.unit
def test_unrelated_variables_are_ignored() -> None:
    settings = load_ingestion_settings({**REQUIRED, "ANTHROPIC_API_KEY": "secret", "HOME": "/x"})

    assert settings.jwt_issuer == "fleet-monitor"


PROCESSOR_REQUIRED = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
    "DB_HOST": "db",
    "DB_NAME": "fleet",
    "PROCESSOR_DB_PASSWORD_FILE": "/run/secrets/processor_rw_password",
}


@pytest.mark.unit
def test_processor_defaults_follow_the_design() -> None:
    settings = load_processor_settings(PROCESSOR_REQUIRED)

    assert settings.kafka_topic_telemetry_raw == "telemetry.raw.v1"
    assert settings.kafka_consumer_group == "processor"
    assert (settings.consumer_max_records, settings.consumer_timeout_ms) == (500, 200)
    assert (settings.db_pool_min_size, settings.db_pool_max_size) == (2, 6)
    assert (settings.db_retry_base_s, settings.db_retry_max_s) == (1.0, 30.0)
    assert settings.processor_db_user == "processor_rw"
    assert settings.health_host == "127.0.0.1"


@pytest.mark.unit
def test_processor_missing_password_file_names_the_variable() -> None:
    env = {k: v for k, v in PROCESSOR_REQUIRED.items() if k != "PROCESSOR_DB_PASSWORD_FILE"}

    with pytest.raises(ConfigurationError, match="PROCESSOR_DB_PASSWORD_FILE"):
        load_processor_settings(env)


@pytest.mark.unit
def test_processor_domain_defaults_follow_stream_processing_section_9() -> None:
    dump = load_processor_settings(PROCESSOR_REQUIRED).model_dump()

    assert {
        name: dump.get(name)
        for name in (
            "stop_speed_kmh",
            "stop_radius_m",
            "stop_min_seconds",
            "stop_exit_speed_kmh",
            "stop_exit_radius_m",
            "stop_alert_minutes",
            "offline_after_minutes",
            "live_threshold_s",
            "sweep_interval_s",
            "worker_failure_threshold",
        )
    } == {
        "stop_speed_kmh": 3.0,
        "stop_radius_m": 30.0,
        "stop_min_seconds": 60.0,
        "stop_exit_speed_kmh": 5.0,
        "stop_exit_radius_m": 50.0,
        "stop_alert_minutes": 20.0,
        "offline_after_minutes": 5.0,
        "live_threshold_s": 120.0,
        "sweep_interval_s": 30.0,
        "worker_failure_threshold": 10,
    }


@pytest.mark.unit
def test_processor_outbox_and_topic_defaults_follow_the_design() -> None:
    dump = load_processor_settings(PROCESSOR_REQUIRED).model_dump()

    assert {
        name: dump.get(name)
        for name in (
            "outbox_relay_interval_s",
            "outbox_batch",
            "outbox_retention_hours",
            "outbox_purge_batch",
            "outbox_purge_max_rows",
            "consumer_conflict_retries",
            "shutdown_workers_timeout_s",
            "shutdown_publish_timeout_s",
            "shutdown_close_timeout_s",
            "shutdown_deadline_s",
            "outbox_stale_after_minutes",
            "outbox_purge_interval_s",
            "kafka_publish_timeout_s",
            "kafka_topic_state_changed",
            "kafka_topic_alerts",
            "kafka_topic_dlq",
        )
    } == {
        "outbox_relay_interval_s": 1.0,
        "outbox_batch": 500,
        "outbox_retention_hours": 6.0,
        "outbox_purge_batch": 10_000,
        "outbox_purge_max_rows": 100_000,
        "consumer_conflict_retries": 5,
        "shutdown_workers_timeout_s": 20.0,
        "shutdown_publish_timeout_s": 3.0,
        "shutdown_close_timeout_s": 5.0,
        "shutdown_deadline_s": 45.0,
        "outbox_stale_after_minutes": 5.0,
        "outbox_purge_interval_s": 60.0,
        "kafka_publish_timeout_s": 5.0,
        "kafka_topic_state_changed": "vehicle.state-changed.v1",
        "kafka_topic_alerts": "alerts.v1",
        "kafka_topic_dlq": "telemetry.raw.dlq.v1",
    }


@pytest.mark.unit
def test_processor_domain_settings_can_be_overridden_from_the_environment() -> None:
    settings = load_processor_settings(
        {**PROCESSOR_REQUIRED, "STOP_ALERT_MINUTES": "2", "OUTBOX_BATCH": "50"}
    )
    dump = settings.model_dump()

    assert dump.get("stop_alert_minutes") == 2.0
    assert dump.get("outbox_batch") == 50


@pytest.mark.unit
def test_the_worst_case_of_the_shutdown_fits_in_its_deadline_and_in_the_compose_grace_period() -> (
    None
):
    """AUD-001: 20 + 3 + 4 x 5 = 43 s <= 45 s of deadline < 50 s of `stop_grace_period`."""
    settings = load_processor_settings(PROCESSOR_REQUIRED)
    closures = 4  # health server, consumer, producer, pool
    worst_case_s = (
        settings.shutdown_workers_timeout_s
        + settings.shutdown_publish_timeout_s
        + closures * settings.shutdown_close_timeout_s
    )
    compose = (Path(__file__).parents[5] / "infra" / "docker-compose.yml").read_text()
    processor = compose[compose.index("\n  processor:") :]
    grace_s = float(re.search(r"stop_grace_period: (\d+)s", processor).group(1))  # type: ignore[union-attr]

    assert worst_case_s == 43.0
    assert worst_case_s <= settings.shutdown_deadline_s < grace_s


FLEET_API_REQUIRED = {
    "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
    "DB_HOST": "db",
    "DB_NAME": "fleet",
    "FLEET_API_DB_PASSWORD_FILE": "/run/secrets/fleet_api_password",
    "SESSION_JWT_PRIVATE_KEY_PATH": "/run/secrets/session_signing_private.pem",
    "SESSION_JWT_PUBLIC_KEY_PATH": "/run/secrets/session_signing_public.pem",
    "JWT_ISSUER": "fleet-monitor",
    "ALLOWED_ORIGIN": "http://localhost:8080",
}


@pytest.mark.unit
def test_fleet_api_defaults_match_the_design() -> None:
    settings = load_fleet_api_settings(FLEET_API_REQUIRED)

    assert settings.fleet_api_db_user == "fleet_api"
    assert settings.session_jwt_audience == "fleet-dashboard"
    assert settings.operator_session_hours == 8.0
    assert settings.login_attempts_per_minute == 5
    assert settings.stream_window_s == 1.0
    assert settings.stream_heartbeat_s == 15.0
    assert settings.stream_remembered_ids == 100_000
    assert settings.trust_forwarded_for is False


@pytest.mark.unit
@pytest.mark.parametrize("missing", ["ALLOWED_ORIGIN", "SESSION_JWT_PRIVATE_KEY_PATH"])
def test_fleet_api_requires_its_secrets_and_the_origin(missing: str) -> None:
    env = {k: v for k, v in FLEET_API_REQUIRED.items() if k != missing}

    with pytest.raises(ConfigurationError, match=missing):
        load_fleet_api_settings(env)
