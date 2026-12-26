# SPDX-License-Identifier: AGPL-3.0-only
"""Persist first-run setup and local login sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    auth_state = op.create_table(
        "auth_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text()),
        sa.Column("bootstrap_digest", sa.Text()),
        sa.Column("bootstrap_expires", sa.Integer()),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("mode IN ('unclaimed', 'disabled', 'password')"),
        sa.CheckConstraint("(mode = 'password') = (password_hash IS NOT NULL)"),
        sa.CheckConstraint("(bootstrap_digest IS NULL) = (bootstrap_expires IS NULL)"),
        sa.CheckConstraint("mode = 'unclaimed' OR bootstrap_digest IS NULL"),
    )
    op.bulk_insert(auth_state, [{"id": 1, "mode": "unclaimed"}])
    op.create_table(
        "auth_session",
        sa.Column("token_digest", sa.Text(), primary_key=True),
        sa.Column("expires", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("auth_session")
    op.drop_table("auth_state")
