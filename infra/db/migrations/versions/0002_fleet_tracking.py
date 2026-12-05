"""Fleet tracking: zones, vehicle state, stops, alerts and the transactional outbox.

Revision ID: 0002
Revises: 0001

Matches docs/05-data/data-model.md section 2.3, plus `vehicle_state.stop_candidate_since`
(the start of a stop that is not confirmed yet) and `fleet.outbox` (design decision 6 of the
change `fleet-tracking-domain`). Purely additive: new tables, indexes and grants.

None of these tables is a hypertable: they are small or updated in place, so they fail the
criteria of ADR-004. `outbox.seq` is `GENERATED ALWAYS AS IDENTITY`, so inserting needs no
privilege on its sequence.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE fleet.zones (
            id        UUID PRIMARY KEY,
            name      TEXT NOT NULL,
            zone_type TEXT NOT NULL CHECK (zone_type IN ('critical', 'restricted', 'depot')),
            area      GEOGRAPHY(POLYGON, 4326) NOT NULL
        )
    """)
    op.execute("CREATE INDEX zones_area_gix ON fleet.zones USING GIST (area)")

    op.execute("""
        CREATE TABLE fleet.vehicle_state (
            vehicle_id           UUID PRIMARY KEY REFERENCES fleet.vehicles (id),
            last_location        GEOGRAPHY(POINT, 4326) NOT NULL,
            last_seen_at         TIMESTAMPTZ NOT NULL,
            last_received_at     TIMESTAMPTZ NOT NULL,
            speed_kmh            REAL,
            status               TEXT NOT NULL CHECK (status IN ('moving', 'stopped', 'offline')),
            stopped_since        TIMESTAMPTZ,
            stop_anchor          GEOGRAPHY(POINT, 4326),
            stop_candidate_since TIMESTAMPTZ,
            current_zone_id      UUID REFERENCES fleet.zones (id),
            updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX vehicle_state_status_idx ON fleet.vehicle_state (status, current_zone_id)"
    )

    op.execute("""
        CREATE TABLE fleet.stops (
            id         UUID PRIMARY KEY,
            vehicle_id UUID NOT NULL REFERENCES fleet.vehicles (id),
            zone_id    UUID REFERENCES fleet.zones (id),
            location   GEOGRAPHY(POINT, 4326) NOT NULL,
            started_at TIMESTAMPTZ NOT NULL,
            ended_at   TIMESTAMPTZ
        )
    """)
    # I2: at most one open stop per vehicle.
    op.execute(
        "CREATE UNIQUE INDEX stops_one_open_per_vehicle ON fleet.stops (vehicle_id) "
        "WHERE ended_at IS NULL"
    )

    op.execute("""
        CREATE TABLE fleet.alerts (
            id           UUID PRIMARY KEY,
            alert_type   TEXT NOT NULL CHECK (alert_type IN ('PROLONGED_STOP_IN_CRITICAL_ZONE')),
            severity     TEXT NOT NULL CHECK (severity IN ('critical', 'warning', 'info')),
            vehicle_id   UUID NOT NULL REFERENCES fleet.vehicles (id),
            stop_id      UUID NOT NULL REFERENCES fleet.stops (id),
            zone_id      UUID REFERENCES fleet.zones (id),
            triggered_at TIMESTAMPTZ NOT NULL,
            status       TEXT NOT NULL DEFAULT 'open'
                         CHECK (status IN ('open', 'acknowledged', 'resolved')),
            UNIQUE (alert_type, stop_id)
        )
    """)
    op.execute("CREATE INDEX alerts_open_idx ON fleet.alerts (status, triggered_at DESC)")

    # Events are written in the same transaction as the state and published afterwards, at
    # least once. `event_id` is deterministic, so a reprocessed batch hits the unique key.
    op.execute("""
        CREATE TABLE fleet.outbox (
            seq           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id      UUID NOT NULL UNIQUE,
            topic         TEXT NOT NULL,
            partition_key UUID NOT NULL,
            payload       JSONB NOT NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            published_at  TIMESTAMPTZ
        )
    """)
    op.execute("CREATE INDEX outbox_pending_idx ON fleet.outbox (seq) WHERE published_at IS NULL")

    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON fleet.vehicle_state, fleet.stops, fleet.alerts "
        "TO processor_rw"
    )
    op.execute("GRANT SELECT ON fleet.zones TO processor_rw")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON fleet.outbox TO processor_rw")
    # verify_ro already gets SELECT through the default privileges of 0001; the explicit grant
    # keeps this migration correct on its own.
    op.execute(
        "GRANT SELECT ON fleet.zones, fleet.vehicle_state, fleet.stops, fleet.alerts, "
        "fleet.outbox TO verify_ro"
    )


def downgrade() -> None:
    # Dropping the tables drops the grants on them; the roles and the 0001 grants stay.
    op.execute("DROP TABLE fleet.outbox")
    op.execute("DROP TABLE fleet.alerts")
    op.execute("DROP TABLE fleet.stops")
    op.execute("DROP TABLE fleet.vehicle_state")
    op.execute("DROP TABLE fleet.zones")
