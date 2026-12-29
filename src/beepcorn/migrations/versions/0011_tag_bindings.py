# SPDX-License-Identifier: AGPL-3.0-only
"""Persist verified tag IDs independently of card designs and printing."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tag_binding",
        sa.Column("tag_id", sa.Text(), primary_key=True),
        sa.Column(
            "card_id",
            sa.Integer(),
            sa.ForeignKey("card.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_tag_binding_card", "tag_binding", ["card_id"])


def downgrade() -> None:
    op.drop_table("tag_binding")
