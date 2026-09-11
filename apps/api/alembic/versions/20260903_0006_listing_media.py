"""Add image and video assets for renter-submitted listings."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260903_0006"
down_revision: str | None = "20260903_0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "listing_media",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("upload_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("uploader_user_id", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("storage_backend", sa.Text(), nullable=False),
        sa.Column("storage_bucket", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False, unique=True),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "media_type IN ('image','video')", name="ck_listing_media_type"
        ),
        sa.CheckConstraint("byte_size > 0", name="ck_listing_media_size"),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], ondelete="RESTRICT", onupdate="RESTRICT"
        ),
    )
    op.create_index("ix_listing_media_listing_id", "listing_media", ["listing_id"])
    op.create_index(
        "ix_listing_media_upload_session", "listing_media", ["upload_session_id"]
    )


def downgrade() -> None:
    op.drop_table("listing_media")
