"""Create authenticated user shortlist persistence.

Revision ID: 20260825_0003
Revises: 20260823_0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260825_0003"
down_revision: str | None = "20260823_0002"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shortlists",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("listing_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["listing_id"], ["listings.id"], ondelete="CASCADE", onupdate="RESTRICT"
        ),
        sa.UniqueConstraint(
            "user_id", "listing_id", name="uq_shortlists_user_listing"
        ),
    )
    op.create_index("ix_shortlists_user_id", "shortlists", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_shortlists_user_id", table_name="shortlists")
    op.drop_table("shortlists")
