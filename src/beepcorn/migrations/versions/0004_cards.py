# SPDX-License-Identifier: AGPL-3.0-only
"""Add cards, immutable design revisions and revision-specific print state."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "card",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("server_id", sa.Text(), nullable=False),
        sa.Column("media_key", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("playback_overrides", sa.JSON(), nullable=False),
        sa.CheckConstraint("kind IN ('film', 'series')"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "card_design_revision",
        sa.Column(
            "card_id",
            sa.Integer(),
            sa.ForeignKey("card.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.CheckConstraint("revision > 0"),
    )
    op.create_table(
        "card_print_state",
        sa.Column("card_id", sa.Integer(), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["card_id", "revision"],
            ["card_design_revision.card_id", "card_design_revision.revision"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("card_print_state")
    op.drop_table("card_design_revision")
    op.drop_table("card")
