"""Add approved single-listing normalization provenance.

Revision ID: 20260823_0002
Revises: 20260822_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260823_0002"
down_revision: str | None = "20260822_0001"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("listing_observations", sa.Column("listing_url", sa.Text()))
    op.add_column("listing_observations", sa.Column("title", sa.Text()))
    op.add_column("listing_observations", sa.Column("description", sa.Text()))
    op.add_column(
        "listing_observations",
        sa.Column("normalization_rule_set_version", sa.Text()),
    )
    op.add_column("listing_observations", sa.Column("source_provenance", sa.Text()))
    op.add_column(
        "listing_observations",
        sa.Column("normalization_metadata", postgresql.JSONB()),
    )
    op.create_check_constraint(
        "ck_listing_observations_source_provenance",
        "listing_observations",
        "source_provenance IS NULL OR source_provenance IN ('approved','user_provided')",
    )
    op.create_check_constraint(
        "ck_listing_observations_normalization_metadata",
        "listing_observations",
        "(normalization_rule_set_version IS NULL AND source_provenance IS NULL AND normalization_metadata IS NULL) OR (normalization_rule_set_version IS NOT NULL AND source_provenance IS NOT NULL AND normalization_metadata IS NOT NULL)",
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM listing_observations "
            "WHERE normalization_rule_set_version IS NOT NULL)"
        )
    ):
        raise RuntimeError("refusing to discard normalization provenance")
    op.drop_constraint(
        "ck_listing_observations_normalization_metadata",
        "listing_observations",
        type_="check",
    )
    op.drop_constraint(
        "ck_listing_observations_source_provenance",
        "listing_observations",
        type_="check",
    )
    op.drop_column("listing_observations", "normalization_metadata")
    op.drop_column("listing_observations", "source_provenance")
    op.drop_column("listing_observations", "normalization_rule_set_version")
    op.drop_column("listing_observations", "description")
    op.drop_column("listing_observations", "title")
    op.drop_column("listing_observations", "listing_url")
