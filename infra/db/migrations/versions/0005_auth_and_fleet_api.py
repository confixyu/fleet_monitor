"""Operator accounts (`auth` schema) and the read-only `fleet_api` role.

Revision ID: 0005
Revises: 0004

Change `operator-dashboard`. Matches docs/05-data/data-model.md sections 2.4 and 3, with the
narrower grants of the change design: `fleet_api` reads only what it serves (the state of the
vehicles, their catalog, the zones, the alerts) and the operator accounts. It cannot read the
history, the outbox, the devices or the stops, and it cannot write anywhere.

The role is created NOLOGIN and without a password, like the others: `bootstrap_roles.py` enables
LOGIN and sets the password from the mounted secret. The operator row is not created here: the
seed hashes the password with Argon2id, and a migration must never carry a password.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA auth")
    op.execute("""
        CREATE TABLE auth.operators (
            id            UUID PRIMARY KEY,
            email         TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role          TEXT NOT NULL DEFAULT 'operator' CHECK (role IN ('operator')),
            disabled_at   TIMESTAMPTZ,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # Roles are cluster-wide: tolerate a cluster where an earlier database created it.
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fleet_api') THEN
                CREATE ROLE fleet_api NOLOGIN;
            END IF;
        END
        $$
    """)
    # data-model.md section 3: a runaway query is cancelled by the database itself.
    op.execute("ALTER ROLE fleet_api SET statement_timeout = '5s'")

    op.execute("GRANT USAGE ON SCHEMA fleet, auth TO fleet_api")
    op.execute(
        "GRANT SELECT ON fleet.vehicle_state, fleet.vehicles, fleet.zones, fleet.alerts "
        "TO fleet_api"
    )
    op.execute("GRANT SELECT ON auth.operators TO fleet_api")


def downgrade() -> None:
    op.execute("DROP SCHEMA auth CASCADE")
    # DROP OWNED releases the grants left in this database (on fleet.*) before the role goes.
    op.execute("DROP OWNED BY fleet_api")
    op.execute("DROP ROLE fleet_api")
