# SPDX-License-Identifier: AGPL-3.0-only
"""Store playback defaults separately from individual card overrides."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "playback_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("preferences", sa.JSON(), nullable=False),
        sa.CheckConstraint("id = 1"),
    )


def downgrade() -> None:
    op.drop_table("playback_settings")
