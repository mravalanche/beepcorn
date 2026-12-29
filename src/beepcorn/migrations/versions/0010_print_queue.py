# SPDX-License-Identifier: AGPL-3.0-only
"""Keep one shared print queue and its preferences across restarts."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "print_preferences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sheet", sa.JSON(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("unit IN ('mm', 'in')"),
    )
    op.create_table(
        "print_queue",
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("card_id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["card_id", "revision"],
            ["card_design_revision.card_id", "card_design_revision.revision"],
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table("print_queue")
    op.drop_table("print_preferences")
