# SPDX-License-Identifier: AGPL-3.0-only
"""Record reader roles and shared playback destinations."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "playback_destinations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("tv_entity_id", sa.String(255), nullable=False),
        sa.Column("input_entity_id", sa.String(255), nullable=False),
        sa.Column("input_source", sa.String(128), nullable=False),
        sa.Column("player_entity_id", sa.String(255), nullable=False, unique=True),
    )
    op.create_table(
        "readers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("ha_device_id", sa.String(255), nullable=False, unique=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column(
            "destination_id",
            sa.String(36),
            sa.ForeignKey("playback_destinations.id", ondelete="RESTRICT"),
        ),
        sa.Column("plex_profile_id", sa.String(255)),
        sa.CheckConstraint(
            "(role = 'programming' AND destination_id IS NULL AND plex_profile_id IS NULL) "
            "OR (role IN ('playback', 'both') "
            "AND destination_id IS NOT NULL AND plex_profile_id IS NOT NULL)",
            name="ck_readers_role_configuration",
        ),
    )
    op.create_index("ix_readers_destination_id", "readers", ["destination_id"])


def downgrade() -> None:
    op.drop_table("readers")
    op.drop_table("playback_destinations")
