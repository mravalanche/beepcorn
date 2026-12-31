# SPDX-License-Identifier: AGPL-3.0-only
"""Leave unproven client mappings empty on upgrade."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

roles = ("remote_entity_id", "plex_entity_id", "scan_entity_id")


def upgrade() -> None:
    for role in roles:
        op.add_column("playback_destinations", sa.Column(role, sa.String(255)))
    for role in roles[:2]:
        op.create_index(
            "uq_destination_" + role, "playback_destinations", [role], unique=True
        )
    op.create_table(
        "destination_registry",
        sa.Column(
            "destination_id",
            sa.String(36),
            sa.ForeignKey("playback_destinations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("identities", sa.JSON(), nullable=False),
    )
    op.add_column(
        "readers",
        sa.Column(
            "apollo_verified", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_table("destination_registry")
    op.drop_column("readers", "apollo_verified")
    for role in roles[:2]:
        op.drop_index("uq_destination_" + role, table_name="playback_destinations")
    for role in roles:
        op.drop_column("playback_destinations", role)
