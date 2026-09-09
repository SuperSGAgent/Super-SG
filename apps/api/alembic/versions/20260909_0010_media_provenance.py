"""Add public media provenance and scope.

Revision ID: 20260909_0010
Revises: 20260909_0009
"""

import sqlalchemy as sa

from alembic import op

revision = "20260909_0010"
down_revision = "20260909_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "listing_media",
        sa.Column("media_scope", sa.Text(), nullable=False, server_default="unit"),
    )
    op.create_check_constraint(
        "ck_listing_media_scope",
        "listing_media",
        "media_scope IN ('unit','development')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_listing_media_scope", "listing_media", type_="check")
    op.drop_column("listing_media", "media_scope")
