# SPDX-License-Identifier: AGPL-3.0-only
"""Store a selected artwork snapshot with each card design revision."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("card_design_revision", sa.Column("artwork_png", sa.LargeBinary()))


def downgrade() -> None:
    op.drop_column("card_design_revision", "artwork_png")
