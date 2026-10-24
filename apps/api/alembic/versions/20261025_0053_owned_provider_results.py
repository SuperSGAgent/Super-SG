"""Tenant-scoped successful provider result cache and request coalescing leases."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261025_0053"
down_revision = "20261025_0052"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("owned_provider_results",
        sa.Column("cache_key", sa.CHAR(64), primary_key=True),
        sa.Column("owner_user_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_owned_provider_expiry", "owned_provider_results", ["owner_user_id", "expires_at"])


def downgrade():
    op.drop_table("owned_provider_results")
