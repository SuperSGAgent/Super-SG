"""Extend canonical listing media for authenticated owner uploads.

Revision ID: 20260909_0008
Revises: 20260909_0007
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260909_0008"
down_revision: str | None = "20260909_0007"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.alter_column("listing_media", "listing_id", nullable=True)
    op.alter_column("listing_media", "source_url", nullable=True)
    op.drop_constraint("ck_listing_media_valid", "listing_media", type_="check")
    op.create_check_constraint(
        "ck_listing_media_valid",
        "listing_media",
        "(mime_type LIKE 'image/%' OR mime_type LIKE 'video/%') AND byte_size > 0",
    )
    op.add_column(
        "listing_media",
        sa.Column("upload_session_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("listing_media", sa.Column("uploader_user_id", sa.Text(), nullable=True))
    op.add_column("listing_media", sa.Column("media_type", sa.Text(), nullable=True))
    op.add_column("listing_media", sa.Column("original_filename", sa.Text(), nullable=True))
    op.add_column("listing_media", sa.Column("storage_backend", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_listing_media_type",
        "listing_media",
        "media_type IS NULL OR media_type IN ('image','video')",
    )
    op.create_index(
        "ix_listing_media_upload_session", "listing_media", ["upload_session_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_listing_media_upload_session", table_name="listing_media")
    op.drop_constraint("ck_listing_media_type", "listing_media", type_="check")
    op.drop_column("listing_media", "storage_backend")
    op.drop_column("listing_media", "original_filename")
    op.drop_column("listing_media", "media_type")
    op.drop_column("listing_media", "uploader_user_id")
    op.drop_column("listing_media", "upload_session_id")
    op.drop_constraint("ck_listing_media_valid", "listing_media", type_="check")
    op.create_check_constraint(
        "ck_listing_media_valid",
        "listing_media",
        "mime_type LIKE 'image/%' AND byte_size >= 0",
    )
    op.alter_column("listing_media", "source_url", nullable=False)
    op.alter_column("listing_media", "listing_id", nullable=False)
