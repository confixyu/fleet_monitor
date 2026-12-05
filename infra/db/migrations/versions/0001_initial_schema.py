"""Initial schema: extensions, schemas, vehicles, devices, telemetry history and roles.

Revision ID: 0001
Revises:

Matches docs/05-data/data-model.md sections 1 to 3. The roles are created NOLOGIN and
without a password: `bootstrap_roles.py` enables LOGIN and sets the passwords from the
mounted secrets, so no password ever enters a migration.

Chunk interval of 6 hours: the active chunk plus its indexes must stay near 25 % of the RAM
of a 16 GB machine (calculation in ADR-004 and data-model.md section 2.1).
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.execute("CREATE SCHEMA telemetry")
    op.execute("CREATE SCHEMA fleet")

    op.execute("""
        CREATE TABLE fleet.vehicles (
            id         UUID PRIMARY KEY,
            plate      TEXT NOT NULL UNIQUE,
            alias      TEXT,
            active     BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE fleet.devices (
            id         UUID PRIMARY KEY,
            vehicle_id UUID NOT NULL REFERENCES fleet.vehicles (id),
            label      TEXT,
            revoked_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    op.execute("""
        CREATE TABLE telemetry.telemetry_points (
            vehicle_id  UUID        NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL,
            received_at TIMESTAMPTZ NOT NULL,
            event_id    UUID        NOT NULL,
            device_id   UUID        NOT NULL,
            location    GEOGRAPHY(POINT, 4326) NOT NULL,
            accuracy_m  REAL,
            speed_kmh   REAL,
            heading_deg REAL,
            battery_pct SMALLINT,
            PRIMARY KEY (vehicle_id, recorded_at)
        )
    """)
    op.execute("""
        SELECT create_hypertable(
            'telemetry.telemetry_points', by_range('recorded_at', INTERVAL '6 hours')
        )
    """)
    op.execute("""
        ALTER TABLE telemetry.telemetry_points SET (
            timescaledb.compress,
            timescaledb.compress_segmentby = 'vehicle_id',
            timescaledb.compress_orderby = 'recorded_at DESC'
        )
    """)
    # 7 days is beyond the 24 h offline window, so late data lands in uncompressed chunks.
    op.execute("SELECT add_compression_policy('telemetry.telemetry_points', INTERVAL '7 days')")
    op.execute("SELECT add_retention_policy('telemetry.telemetry_points', INTERVAL '90 days')")

    # Roles are cluster-wide: tolerate a cluster where an earlier database created them.
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'processor_rw') THEN
                CREATE ROLE processor_rw NOLOGIN;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'verify_ro') THEN
                CREATE ROLE verify_ro NOLOGIN;
            END IF;
        END
        $$
    """)
    # statement_timeout per role (data-model.md section 3).
    op.execute("ALTER ROLE processor_rw SET statement_timeout = '30s'")
    op.execute("ALTER ROLE verify_ro SET statement_timeout = '60s'")

    # processor_rw: append to the history, read the catalog of vehicles and devices.
    op.execute("GRANT USAGE ON SCHEMA telemetry, fleet TO processor_rw")
    op.execute("GRANT INSERT ON telemetry.telemetry_points TO processor_rw")
    op.execute("GRANT SELECT ON fleet.vehicles, fleet.devices TO processor_rw")

    # verify_ro: read-only on both schemas, including tables created by later migrations.
    op.execute("GRANT USAGE ON SCHEMA telemetry, fleet TO verify_ro")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA telemetry, fleet TO verify_ro")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA telemetry, fleet GRANT SELECT ON TABLES TO verify_ro"
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA telemetry CASCADE")
    op.execute("DROP SCHEMA fleet CASCADE")
    # DROP OWNED releases the default privileges and any grant left in this database.
    op.execute("DROP OWNED BY processor_rw")
    op.execute("DROP ROLE processor_rw")
    op.execute("DROP OWNED BY verify_ro")
    op.execute("DROP ROLE verify_ro")
    # The extensions stay: they belong to the instance, not to this schema.
