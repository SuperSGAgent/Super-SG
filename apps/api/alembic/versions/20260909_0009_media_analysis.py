"""Store multimodal analysis for listing media.

Revision ID: 20260909_0009
Revises: 20260909_0008
"""

import sqlalchemy as sa

from alembic import op

revision = "20260909_0009"
down_revision = "20260909_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listing_media", sa.Column("analysis", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("listing_media", "analysis")
