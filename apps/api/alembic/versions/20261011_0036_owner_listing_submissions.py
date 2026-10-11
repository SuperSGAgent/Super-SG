"""Add backend-only owner publication receipts without modifying existing listings.

Revision ID: 20261011_0036
Revises: 20260915_0035
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261011_0036"
down_revision: str | None = "20260915_0035"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "owner_listing_submissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_user_id", sa.Text(), nullable=False),
        sa.Column("upload_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("listing_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("request_hash", sa.CHAR(64), nullable=False),
        sa.Column("fingerprint_version", sa.Text(), nullable=False),
        sa.Column("content_fingerprint", sa.CHAR(64), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column(
            "listing_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("listings.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "observation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("listing_observations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("response_payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "outcome IN ('created','duplicate')", name="ck_owner_submission_outcome"
        ),
        sa.CheckConstraint(
            "request_hash ~ '^[0-9a-f]{64}$' AND content_fingerprint ~ '^[0-9a-f]{64}$'",
            name="ck_owner_submission_hashes",
        ),
    )
    op.create_index(
        "uq_owner_submission_operation",
        "owner_listing_submissions",
        ["owner_user_id", "upload_session_id"],
        unique=True,
    )
    op.create_index(
        "uq_owner_submission_content",
        "owner_listing_submissions",
        ["owner_user_id", "source_id", "fingerprint_version", "content_fingerprint"],
        unique=True,
        postgresql_where=sa.text("outcome = 'created'"),
    )
    op.execute("REVOKE ALL ON TABLE owner_listing_submissions FROM PUBLIC")
    for role in ("anon", "authenticated"):
        if op.get_bind().scalar(
            sa.text("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=:role)"),
            {"role": role},
        ):
            op.execute(f'REVOKE ALL ON TABLE owner_listing_submissions FROM "{role}"')


def downgrade() -> None:
    # Removes retry/audit protection only. Export receipts before a real downgrade.
    # No core listing, observation or media is removed.
    op.drop_table("owner_listing_submissions")
