"""Outbox quarantine, an index on `alerts (stop_id)` and tighter privileges for `processor_rw`.

Revision ID: 0003
Revises: 0002

Review of `fleet-tracking-domain`:
- M10: a row that Kafka rejects for good (message too large, invalid topic) is quarantined, not
  retried: `failed_at` says when and `last_error` says why (the error type only, never the
  payload). The pending index leaves quarantined rows out, so they cost the relay nothing.
- m16: `alerts (stop_id)`: the foreign key to `stops` had no index on the referencing side.
- m21: the processor never updates `alerts` (`ON CONFLICT DO NOTHING`), and on `outbox` it only
  writes the publication outcome, so its `UPDATE` is limited to exactly that.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE fleet.outbox ADD COLUMN failed_at TIMESTAMPTZ")
    op.execute("ALTER TABLE fleet.outbox ADD COLUMN last_error TEXT")
    op.execute("DROP INDEX fleet.outbox_pending_idx")
    op.execute(
        "CREATE INDEX outbox_pending_idx ON fleet.outbox (seq) "
        "WHERE published_at IS NULL AND failed_at IS NULL"
    )

    op.execute("CREATE INDEX alerts_stop_id_idx ON fleet.alerts (stop_id)")

    op.execute("REVOKE UPDATE ON fleet.alerts FROM processor_rw")
    op.execute("REVOKE UPDATE ON fleet.outbox FROM processor_rw")
    op.execute("GRANT UPDATE (published_at, failed_at, last_error) ON fleet.outbox TO processor_rw")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (published_at, failed_at, last_error) ON fleet.outbox FROM processor_rw")
    op.execute("GRANT UPDATE ON fleet.outbox TO processor_rw")
    op.execute("GRANT UPDATE ON fleet.alerts TO processor_rw")

    op.execute("DROP INDEX fleet.alerts_stop_id_idx")

    op.execute("DROP INDEX fleet.outbox_pending_idx")
    op.execute("CREATE INDEX outbox_pending_idx ON fleet.outbox (seq) WHERE published_at IS NULL")
    op.execute("ALTER TABLE fleet.outbox DROP COLUMN last_error")
    op.execute("ALTER TABLE fleet.outbox DROP COLUMN failed_at")
