# SPDX-License-Identifier: AGPL-3.0-only
"""Store the Plex catalogue by account and server."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "catalogue_items",
        sa.Column("server_id", sa.String(), primary_key=True),
        sa.Column("account_profile_id", sa.String(), primary_key=True),
        sa.Column("rating_key", sa.String(), primary_key=True),
        sa.Column("library_id", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("search_title", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("year", sa.Integer()),
        sa.Column("guid", sa.String()),
        sa.Column("missing", sa.Boolean(), nullable=False),
        sa.CheckConstraint("kind IN ('film', 'series')"),
    )
    op.create_index(
        "ix_catalogue_scope_title",
        "catalogue_items",
        ["server_id", "account_profile_id", "search_title", "rating_key"],
    )


def downgrade() -> None:
    op.drop_table("catalogue_items")
