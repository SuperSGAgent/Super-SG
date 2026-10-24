"""Rebuildable versioned source evidence; original observations remain unchanged."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261025_0052"
down_revision = "20261024_0051"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("listing_evidence_projections",
        sa.Column("observation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("listing_observations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("input_sha256", sa.CHAR(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade():
    # Derived cache only; no source/business JSON vocabulary or history was added.
    op.drop_table("listing_evidence_projections")
