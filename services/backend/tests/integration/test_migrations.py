"""Initial migration against a real TimescaleDB with PostGIS (RNF-07, D2, D3)."""

import psycopg
import pytest
from psycopg import errors

from fleet.processor.infrastructure.outbox_relay import PURGE_PUBLISHED_SQL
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


NEW_TABLES = ["alerts", "outbox", "stops", "vehicle_state", "zones"]
VEHICLE_ID = "00000000-0000-0000-0000-0000000000a1"
ZONE_ID = "00000000-0000-0000-0000-0000000000b1"
STOP_ID = "00000000-0000-0000-0000-0000000000c1"
POINT = "ST_SetSRID(ST_MakePoint(-74.08, 4.65), 4326)::geography"
INSERT_STOP = (
    "INSERT INTO fleet.stops (id, vehicle_id, location, started_at) "  # noqa: S608 - test constants
    f"VALUES (%s, '{VEHICLE_ID}', {POINT}, now())"
)
INSERT_ALERT = (
    "INSERT INTO fleet.alerts (id, alert_type, severity, vehicle_id, stop_id, triggered_at) "  # noqa: S608 - test constants
    f"VALUES (%s, 'PROLONGED_STOP_IN_CRITICAL_ZONE', 'critical', '{VEHICLE_ID}', "
    f"'{STOP_ID}', now())"
)
INSERT_STATE = (
    "INSERT INTO fleet.vehicle_state "  # noqa: S608 - test constants
    "(vehicle_id, last_location, last_seen_at, last_received_at, status, stop_candidate_since) "
    f"VALUES ('{VEHICLE_ID}', {POINT}, now(), now(), 'stopped', now())"
)
INSERT_OUTBOX = (
    "INSERT INTO fleet.outbox (event_id, topic, partition_key, payload) "
    "VALUES (gen_random_uuid(), 'alerts.v1', gen_random_uuid(), '{}'::jsonb)"
)
INSERT_ZONE = (
    "INSERT INTO fleet.zones (id, name, zone_type, area) VALUES "  # noqa: S608 - test constants
    f"('{ZONE_ID}', 'z', 'critical', ST_GeogFromText("
    "'POLYGON((-74.1 4.6, -74.0 4.6, -74.0 4.7, -74.1 4.6))'))"
)


def _with_vehicle(connection: psycopg.Connection) -> None:
    connection.execute(
        f"INSERT INTO fleet.vehicles (id, plate) VALUES ('{VEHICLE_ID}', 'TST-0001')"  # noqa: S608 - test constants
    )


def test_new_tables_and_indexes_exist(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    tables = _scalar(
        database,
        "SELECT array_agg(table_name::text ORDER BY table_name) FROM information_schema.tables "  # noqa: S608 - test constants
        f"WHERE table_schema = 'fleet' AND table_name = ANY ({_array(NEW_TABLES)})",
    )
    indexes = _scalar(
        database,
        "SELECT array_agg(indexname::text ORDER BY indexname) FROM pg_indexes WHERE schemaname = "
        "'fleet' AND indexname IN ('zones_area_gix', 'stops_one_open_per_vehicle', "
        "'outbox_pending_idx', 'alerts_open_idx', 'vehicle_state_status_idx')",
    )
    pending_predicate = _scalar(
        database,
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'outbox_pending_idx'",
    )
    gist = _scalar(database, "SELECT indexdef FROM pg_indexes WHERE indexname = 'zones_area_gix'")

    assert tables == NEW_TABLES
    assert indexes is not None and len(list(indexes)) == 5
    assert "published_at IS NULL" in str(pending_predicate)
    assert "gist" in str(gist).lower()


def _array(names: list[str]) -> str:
    return "ARRAY[" + ", ".join(f"'{n}'" for n in names) + "]"


def test_a_second_open_stop_for_a_vehicle_is_rejected(database: TestDatabase) -> None:
    """I2: at most one open stop per vehicle."""
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        _with_vehicle(connection)
        connection.execute(INSERT_STOP, (STOP_ID,))
        with pytest.raises(errors.UniqueViolation):
            connection.execute(INSERT_STOP, ("00000000-0000-0000-0000-0000000000c2",))
        connection.execute("UPDATE fleet.stops SET ended_at = now()")
        connection.execute(INSERT_STOP, ("00000000-0000-0000-0000-0000000000c2",))


def test_a_second_alert_for_a_stop_is_rejected(database: TestDatabase) -> None:
    """I3: one alert per stop and type."""
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        _with_vehicle(connection)
        connection.execute(INSERT_STOP, (STOP_ID,))
        connection.execute(INSERT_ALERT, ("00000000-0000-0000-0000-0000000000d1",))
        with pytest.raises(errors.UniqueViolation):
            connection.execute(INSERT_ALERT, ("00000000-0000-0000-0000-0000000000d2",))


def test_processor_rw_writes_state_stops_alerts_and_outbox_but_not_zones(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        _with_vehicle(connection)
        connection.execute(INSERT_ZONE)
        connection.execute("SET ROLE processor_rw")
        connection.execute(INSERT_STATE)
        connection.execute("UPDATE fleet.vehicle_state SET speed_kmh = 0")
        connection.execute(INSERT_STOP, (STOP_ID,))
        connection.execute("UPDATE fleet.stops SET ended_at = now()")
        connection.execute(INSERT_ALERT, ("00000000-0000-0000-0000-0000000000d1",))
        # GENERATED ALWAYS AS IDENTITY needs no sequence privilege: the INSERT is the proof.
        connection.execute(INSERT_OUTBOX)
        connection.execute("UPDATE fleet.outbox SET published_at = now()")
        connection.execute("DELETE FROM fleet.outbox")
        assert connection.execute("SELECT count(*) FROM fleet.zones").fetchone() == (1,)
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("DELETE FROM fleet.zones")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE fleet.zones SET name = 'x'")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute(INSERT_ZONE.replace(ZONE_ID, "00000000-0000-0000-0000-0000000000b2"))
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("DELETE FROM fleet.vehicle_state")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("DELETE FROM fleet.stops")


def test_verify_ro_reads_but_cannot_write_the_new_tables(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute("SET ROLE verify_ro")
        for table in NEW_TABLES:
            assert connection.execute(f"SELECT count(*) FROM fleet.{table}").fetchone() == (0,)  # noqa: S608 - test constants
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute(INSERT_OUTBOX)
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute(INSERT_ZONE)
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute(INSERT_STATE)
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("DELETE FROM fleet.stops")


def test_outbox_event_id_is_unique_and_seq_is_generated(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        insert = (
            "INSERT INTO fleet.outbox (event_id, topic, partition_key, payload) "
            "VALUES ('00000000-0000-0000-0000-0000000000e1', 't', gen_random_uuid(), '{}')"
        )
        connection.execute(insert)
        with pytest.raises(errors.UniqueViolation):
            connection.execute(insert)
        with pytest.raises(errors.GeneratedAlways):
            connection.execute(
                "INSERT INTO fleet.outbox (seq, event_id, topic, partition_key, payload) "
                "VALUES (99, gen_random_uuid(), 't', gen_random_uuid(), '{}')"
            )


def test_downgrade_to_0001_removes_the_new_tables_and_keeps_the_rest(
    database: TestDatabase,
) -> None:
    url = database.sqlalchemy_url()
    upgrade(url)

    downgrade(url, "0001")

    remaining = _scalar(
        database,
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'fleet' "  # noqa: S608 - test constants
        f"AND table_name = ANY ({_array(NEW_TABLES)})",
    )
    kept = _scalar(
        database,
        "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'fleet' "
        "AND table_name IN ('vehicles', 'devices')",
    )
    assert remaining == 0
    assert kept == 2
    upgrade(url)  # applying it again works


def test_processor_rw_cannot_update_alerts_and_only_the_outcome_columns_of_the_outbox(
    database: TestDatabase,
) -> None:
    """m21: the processor inserts alerts (ON CONFLICT DO NOTHING) and records publication only."""
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        _with_vehicle(connection)
        connection.execute(INSERT_STOP, (STOP_ID,))
        connection.execute(INSERT_ALERT, ("00000000-0000-0000-0000-0000000000d1",))
        connection.execute(INSERT_OUTBOX)
        connection.execute("SET ROLE processor_rw")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("UPDATE fleet.alerts SET status = 'acknowledged'")
        connection.execute("UPDATE fleet.outbox SET published_at = now()")
        connection.execute("UPDATE fleet.outbox SET failed_at = now(), last_error = 'X'")
        for column in ("payload", "topic", "event_id", "created_at"):
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(f"UPDATE fleet.outbox SET {column} = {column}")  # noqa: S608 - test constants
        # What the relay does for every pass: select the pending rows, mark them, purge old ones.
        connection.execute("SELECT seq FROM fleet.outbox WHERE seq = 1")
        connection.execute(
            "UPDATE fleet.outbox SET published_at = now() WHERE seq = ANY(%s)", ([1],)
        )
        connection.execute("DELETE FROM fleet.outbox WHERE published_at < now()")


def test_outbox_has_quarantine_columns_and_the_pending_index_leaves_them_out(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    columns = _scalar(
        database,
        "SELECT array_agg(column_name::text ORDER BY column_name) FROM information_schema.columns "
        "WHERE table_schema = 'fleet' AND table_name = 'outbox' "
        "AND column_name IN ('failed_at', 'last_error')",
    )
    pending = str(
        _scalar(database, "SELECT indexdef FROM pg_indexes WHERE indexname = 'outbox_pending_idx'")
    )

    assert columns == ["failed_at", "last_error"]
    assert "published_at IS NULL" in pending
    assert "failed_at IS NULL" in pending


def test_alerts_have_an_index_on_the_stop_they_reference(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    definition = _scalar(
        database, "SELECT indexdef FROM pg_indexes WHERE indexname = 'alerts_stop_id_idx'"
    )

    assert "(stop_id)" in str(definition)


def test_downgrade_to_0002_restores_the_grants_and_the_old_outbox(database: TestDatabase) -> None:
    url = database.sqlalchemy_url()
    upgrade(url)

    downgrade(url, "0002")

    columns = _scalar(
        database,
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'fleet' "
        "AND table_name = 'outbox' AND column_name IN ('failed_at', 'last_error')",
    )
    can_update_alerts = _scalar(
        database, "SELECT has_table_privilege('processor_rw', 'fleet.alerts', 'UPDATE')"
    )
    assert columns == 0
    assert can_update_alerts is True
    upgrade(url)  # applying it again works


def test_outbox_has_a_partial_index_on_published_rows_for_the_purge(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    definition = str(
        _scalar(
            database,
            "SELECT coalesce(max(indexdef), '') FROM pg_indexes "
            "WHERE schemaname = 'fleet' AND indexname = 'outbox_published_idx'",
        )
    )

    assert "(published_at)" in definition
    assert "WHERE (published_at IS NOT NULL)" in definition


def test_the_purge_query_uses_the_published_index(database: TestDatabase) -> None:
    """M8: without the index the purge scans the primary key past every pending row."""
    upgrade(database.sqlalchemy_url())
    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO fleet.outbox (event_id, topic, partition_key, payload, published_at) "
            "SELECT gen_random_uuid(), 't', gen_random_uuid(), '{}'::jsonb, "
            "CASE WHEN n > 30000 THEN now() - interval '7 hours' END "
            "FROM generate_series(1, 30050) AS n"
        )
        connection.execute("ANALYZE fleet.outbox")
        connection.execute(f"PREPARE purge (interval, int) AS {PURGE_PUBLISHED_SQL}")
        plan = "\n".join(
            row[0] for row in connection.execute("EXPLAIN EXECUTE purge('6 hours', 100)")
        )

    assert "outbox_published_idx" in plan


def test_downgrade_to_0003_drops_the_published_index(database: TestDatabase) -> None:
    url = database.sqlalchemy_url()
    upgrade(url)

    downgrade(url, "0003")

    remaining = _scalar(
        database, "SELECT count(*) FROM pg_indexes WHERE indexname = 'outbox_published_idx'"
    )
    assert remaining == 0
    upgrade(url)  # applying it again works


# ---------------------------------------------------------------------------
# 0005: auth schema and the `fleet_api` role (change `operator-dashboard`)
# ---------------------------------------------------------------------------
OPERATOR_ID = "00000000-0000-0000-0000-0000000000f1"
INSERT_OPERATOR = (
    "INSERT INTO auth.operators (id, email, password_hash) "  # noqa: S608 - test constants
    f"VALUES ('{OPERATOR_ID}', 'op@example.com', '$argon2id$stub')"
)


def _fleet_api_exists(database: TestDatabase) -> bool:
    return bool(_scalar(database, "SELECT count(*) = 1 FROM pg_roles WHERE rolname = 'fleet_api'"))


def test_fleet_api_role_has_a_five_second_statement_timeout_and_cannot_log_in_yet(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    row = _scalar(
        database,
        "SELECT json_build_object('config', rolconfig, 'login', rolcanlogin) FROM pg_roles "
        "WHERE rolname = 'fleet_api'",
    )

    assert row == {"config": ["statement_timeout=5s"], "login": False}


def test_auth_operators_has_the_documented_shape(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    columns = _scalar(
        database,
        "SELECT array_agg(column_name::text ORDER BY ordinal_position) "
        "FROM information_schema.columns WHERE table_schema = 'auth' AND table_name = 'operators'",
    )

    assert columns == ["id", "email", "password_hash", "role", "disabled_at", "created_at"]


def test_fleet_api_reads_what_it_serves_and_cannot_write_anything(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())
    assert _fleet_api_exists(database)

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        _with_vehicle(connection)
        connection.execute(INSERT_OPERATOR)
        connection.execute("SET ROLE fleet_api")
        for table in ("fleet.vehicles", "fleet.vehicle_state", "fleet.zones", "fleet.alerts"):
            connection.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - test constants
        assert connection.execute("SELECT count(*) FROM auth.operators").fetchone() == (1,)
        for statement in (
            "UPDATE fleet.vehicles SET active = false",
            "DELETE FROM fleet.alerts",
            INSERT_STATE,
            INSERT_OUTBOX,
            INSERT_OPERATOR.replace(OPERATOR_ID, "00000000-0000-0000-0000-0000000000f2"),
            "UPDATE auth.operators SET disabled_at = now()",
            "DELETE FROM auth.operators",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(statement)


def test_fleet_api_cannot_read_the_history_the_outbox_or_the_devices(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())
    assert _fleet_api_exists(database)

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute("SET ROLE fleet_api")
        for table in ("telemetry.telemetry_points", "fleet.outbox", "fleet.devices", "fleet.stops"):
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - test constants


def test_other_roles_cannot_read_the_operators(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())
    assert _fleet_api_exists(database)

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        for role in ("processor_rw", "verify_ro"):
            connection.execute(f"SET ROLE {role}")
            with pytest.raises(errors.InsufficientPrivilege):
                connection.execute("SELECT count(*) FROM auth.operators")
            connection.execute("RESET ROLE")


def test_operator_role_and_email_constraints(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo(), autocommit=True) as connection:
        connection.execute(INSERT_OPERATOR)
        with pytest.raises(errors.UniqueViolation):
            connection.execute(
                INSERT_OPERATOR.replace(OPERATOR_ID, "00000000-0000-0000-0000-0000000000f2")
            )
        with pytest.raises(errors.CheckViolation):
            connection.execute("UPDATE auth.operators SET role = 'admin'")


def test_downgrade_to_0004_removes_auth_and_the_role_and_keeps_the_rest(
    database: TestDatabase,
) -> None:
    url = database.sqlalchemy_url()
    upgrade(url)
    assert _fleet_api_exists(database)

    downgrade(url, "0004")

    leftovers = _scalar(
        database,
        "SELECT (SELECT count(*) FROM information_schema.schemata WHERE schema_name = 'auth') "
        "+ (SELECT count(*) FROM pg_roles WHERE rolname = 'fleet_api')",
    )
    kept = _scalar(database, "SELECT count(*) FROM fleet.alerts")
    assert leftovers == 0
    assert kept == 0
    upgrade(url)  # applying it again works
