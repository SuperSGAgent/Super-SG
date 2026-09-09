"""Add explicit draft/publish lifecycle for administrator-imported listings.

Revision ID: 20260909_0006
Revises: 20260907_0005
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20260909_0006"
down_revision = "20260907_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("publication_status", sa.Text(), nullable=False, server_default="published"))
    op.add_column("listings", sa.Column("published_by", sa.Text()))
    op.add_column("listings", sa.Column("published_at", sa.DateTime(timezone=True)))
    op.add_column("listings", sa.Column("manual_locked_fields", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.create_check_constraint("ck_listings_publication_status", "listings", "publication_status IN ('draft','published','archived')")
    op.create_check_constraint("ck_listings_publication_audit", "listings", "publication_status <> 'published' OR published_at IS NOT NULL OR published_by IS NULL")
    op.create_index("ix_listings_publication_status", "listings", ["publication_status"])


def downgrade() -> None:
    op.drop_index("ix_listings_publication_status", table_name="listings")
    op.drop_constraint("ck_listings_publication_audit", "listings", type_="check")
    op.drop_constraint("ck_listings_publication_status", "listings", type_="check")
    op.drop_column("listings", "manual_locked_fields")
    op.drop_column("listings", "published_at")
    op.drop_column("listings", "published_by")
    op.drop_column("listings", "publication_status")
