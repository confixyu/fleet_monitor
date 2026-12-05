"""Partial indexes of the outbox for the purge and for the quarantine count.

Revision ID: 0004
Revises: 0003

Review of `fleet-tracking-domain`:
- M8: the purge deletes published rows older than the retention, oldest first. Walking the primary
  key skips every pending row on the way; this index holds only published rows, ordered by
  `published_at`, so the purge reads exactly the rows it deletes and no others. Pending and
  quarantined rows are not in it.
- Quarantined rows are few and `/health` reports how many there are: the index keeps that count
  from scanning a table of millions of rows.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX outbox_published_idx ON fleet.outbox (published_at) "
        "WHERE published_at IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX outbox_quarantined_idx ON fleet.outbox (failed_at) "
        "WHERE failed_at IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX fleet.outbox_quarantined_idx")
    op.execute("DROP INDEX fleet.outbox_published_idx")
