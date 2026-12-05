"""Initial migration against a real TimescaleDB with PostGIS (RNF-07, D2, D3)."""

import psycopg
import pytest
from psycopg import errors

from tests.integration.conftest import TestDatabase
from tests.integration.db_tools import downgrade, upgrade

pytestmark = pytest.mark.integration

INSERT_POINT = (
    "INSERT INTO telemetry.telemetry_points "
    "(vehicle_id, recorded_at, received_at, event_id, device_id, location) "
    "VALUES (gen_random_uuid(), now(), now(), gen_random_uuid(), gen_random_uuid(), "
    "ST_SetSRID(ST_MakePoint(-74.08, 4.65), 4326)::geography)"
)


def _scalar(database: TestDatabase, query: str) -> object:
    with psycopg.connect(database.conninfo()) as connection:
        row = connection.execute(query).fetchone()
    assert row is not None
    return row[0]


def test_extensions_and_schemas_exist(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    extensions = _scalar(
        database,
        "SELECT array_agg(extname ORDER BY extname) FROM pg_extension "
        "WHERE extname IN ('timescaledb', 'postgis')",
    )
    schemas = _scalar(
        database,
        "SELECT array_agg(schema_name::text ORDER BY schema_name) FROM information_schema.schemata "
        "WHERE schema_name IN ('telemetry', 'fleet')",
    )

    assert extensions == ["postgis", "timescaledb"]
    assert schemas == ["fleet", "telemetry"]


def test_history_is_a_hypertable_with_six_hour_chunks(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    interval = _scalar(
        database,
        "SELECT time_interval = interval '6 hours' FROM timescaledb_information.dimensions "
        "WHERE hypertable_schema = 'telemetry' AND hypertable_name = 'telemetry_points'",
    )

    assert interval is True


def test_compression_after_7_days_and_retention_after_90_days(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    compression = _scalar(
        database,
        "SELECT (config ->> 'compress_after')::interval = interval '7 days' "
        "FROM timescaledb_information.jobs WHERE hypertable_name = 'telemetry_points' "
        "AND proc_name LIKE 'policy_compression%'",
    )
    retention = _scalar(
        database,
        "SELECT (config ->> 'drop_after')::interval = interval '90 days' "
        "FROM timescaledb_information.jobs WHERE hypertable_name = 'telemetry_points' "
        "AND proc_name = 'policy_retention'",
    )

    assert compression is True
    assert retention is True


def test_history_key_is_vehicle_and_event_time(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    key = _scalar(
        database,
        "SELECT array_agg(a.attname ORDER BY a.attnum) FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey) "
        "WHERE i.indrelid = 'telemetry.telemetry_points'::regclass AND i.indisprimary",
    )

    assert key == ["vehicle_id", "recorded_at"]


def test_history_has_no_unique_index_besides_its_primary_key(database: TestDatabase) -> None:
    """R17: the processor's `ON CONFLICT DO NOTHING` has no target, so it relies on this."""
    upgrade(database.sqlalchemy_url())

    unique_indexes = _scalar(
        database,
        "SELECT array_agg(c.relname::text ORDER BY c.relname) FROM pg_index i "
        "JOIN pg_class c ON c.oid = i.indexrelid "
        "WHERE i.indrelid = 'telemetry.telemetry_points'::regclass AND i.indisunique",
    )
    primary_keys = _scalar(
        database,
        "SELECT array_agg(c.relname::text) FROM pg_index i "
        "JOIN pg_class c ON c.oid = i.indexrelid "
        "WHERE i.indrelid = 'telemetry.telemetry_points'::regclass AND i.indisprimary",
    )

    assert unique_indexes == primary_keys
    assert len(unique_indexes) == 1


def test_verify_ro_cannot_insert_into_the_history(database: TestDatabase) -> None:
    """D2: the verification role is read-only."""
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute("SET ROLE verify_ro")
        assert connection.execute("SELECT count(*) FROM telemetry.telemetry_points").fetchone() == (
            0,
        )
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute(INSERT_POINT)


def test_processor_rw_can_append_but_not_read_the_history(database: TestDatabase) -> None:
    """D2: least privilege for the processor."""
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute("SET ROLE processor_rw")
        connection.execute(INSERT_POINT)
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("SELECT count(*) FROM telemetry.telemetry_points")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE fleet.vehicles SET active = false")
        assert connection.execute("SELECT count(*) FROM fleet.devices").fetchone() == (0,)


def test_roles_have_a_statement_timeout(database: TestDatabase) -> None:
    """D3: a runaway query is cancelled by the database itself."""
    upgrade(database.sqlalchemy_url())

    settings = _scalar(
        database,
        "SELECT json_object_agg(rolname, rolconfig) FROM pg_roles "
        "WHERE rolname IN ('processor_rw', 'verify_ro')",
    )

    assert settings == {
        "processor_rw": ["statement_timeout=30s"],
        "verify_ro": ["statement_timeout=60s"],
    }


def test_roles_cannot_log_in_before_the_bootstrap(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    can_login = _scalar(
        database,
        "SELECT bool_or(rolcanlogin) FROM pg_roles WHERE rolname IN ('processor_rw', 'verify_ro')",
    )

    assert can_login is False


def test_downgrade_to_base_removes_everything_and_can_be_repeated(database: TestDatabase) -> None:
    url = database.sqlalchemy_url()
    upgrade(url)

    downgrade(url, "base")

    leftovers = _scalar(
        database,
        "SELECT (SELECT count(*) FROM information_schema.schemata "
        "WHERE schema_name IN ('telemetry', 'fleet')) "
        "+ (SELECT count(*) FROM pg_roles WHERE rolname IN ('processor_rw', 'verify_ro'))",
    )
    assert leftovers == 0
    upgrade(url)  # the migration can be applied again
