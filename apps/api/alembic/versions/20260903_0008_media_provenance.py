"""Add public media provenance and scope.

Revision ID: 20260903_0008
Revises: 20260903_0007
"""

import sqlalchemy as sa

from alembic import op

revision = "20260903_0008"
down_revision = "20260903_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "listing_media",
        sa.Column("media_scope", sa.Text(), nullable=False, server_default="unit"),
    )
    op.add_column("listing_media", sa.Column("source_url", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_listing_media_scope",
        "listing_media",
        "media_scope IN ('unit','development')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_listing_media_scope", "listing_media", type_="check")
    op.drop_column("listing_media", "source_url")
    op.drop_column("listing_media", "media_scope")
