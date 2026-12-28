# SPDX-License-Identifier: AGPL-3.0-only
"""Store the local Plex installation identity and selected libraries."""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    settings = op.create_table(
        "plex_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("token", sa.Text()),
        sa.Column("selection", sa.JSON(none_as_null=True)),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("revision >= 0"),
    )
    op.bulk_insert(settings, [{"id": 1, "client_id": str(uuid4()), "revision": 0}])


def downgrade() -> None:
    op.drop_table("plex_settings")
