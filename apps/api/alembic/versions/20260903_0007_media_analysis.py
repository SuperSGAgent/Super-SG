"""Store multimodal analysis for listing media.

Revision ID: 20260903_0007
Revises: 20260903_0006
"""

import sqlalchemy as sa

from alembic import op

revision = "20260903_0007"
down_revision = "20260903_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listing_media", sa.Column("analysis", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("listing_media", "analysis")
