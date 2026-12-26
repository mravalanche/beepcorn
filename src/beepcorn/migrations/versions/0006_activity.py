# SPDX-License-Identifier: AGPL-3.0-only
"""Persist ordered activity events and their retention policy."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("occurred_at_ms", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("card_id", sa.Integer()),
        sa.Column("reader_id", sa.String(36)),
        sa.Column("destination_id", sa.String(36)),
        sa.Column("request_id", sa.String(36)),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.CheckConstraint("occurred_at_ms >= 0"),
        # IDs remain unique even if retention empties the event table.
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_activity_events_occurred_at", "activity_events", ["occurred_at_ms"]
    )
    retention = op.create_table(
        "activity_retention",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("days BETWEEN 1 AND 3650"),
    )
    op.bulk_insert(retention, [{"id": 1, "days": 30}])


def downgrade() -> None:
    op.drop_table("activity_retention")
    op.drop_table("activity_events")
