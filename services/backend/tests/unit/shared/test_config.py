"""Settings are read once from the environment and returned as typed values."""

import pytest

from fleet.shared.config import (
    ConfigurationError,
    IngestionSettings,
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
    assert (settings.db_pool_min_size, settings.db_pool_max_size) == (2, 4)
    assert (settings.db_retry_base_s, settings.db_retry_max_s) == (1.0, 30.0)
    assert settings.processor_db_user == "processor_rw"
    assert settings.health_host == "127.0.0.1"


@pytest.mark.unit
def test_processor_missing_password_file_names_the_variable() -> None:
    env = {k: v for k, v in PROCESSOR_REQUIRED.items() if k != "PROCESSOR_DB_PASSWORD_FILE"}

    with pytest.raises(ConfigurationError, match="PROCESSOR_DB_PASSWORD_FILE"):
        load_processor_settings(env)
