"""Add continuous acquisition windows, lifecycle, and similarity metadata.

Revision ID: 20260911_0013
Revises: 20260910_0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260911_0013"
down_revision: str | None = "20260910_0012"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "acquisition_sources",
        sa.Column("discovery_watermark", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "acquisition_sources",
        sa.Column("last_complete_reconciliation_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "acquisition_items",
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "acquisition_items",
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "acquisition_items",
        sa.Column("core_listing_id", postgresql.UUID(as_uuid=True)),
    )
    op.add_column(
        "acquisition_items",
        sa.Column("match_listing_id", postgresql.UUID(as_uuid=True)),
    )
    op.add_column("acquisition_items", sa.Column("match_score", sa.Numeric(5, 4)))
    op.add_column("acquisition_items", sa.Column("match_resolution", sa.Text()))
    op.add_column(
        "acquisition_items",
        sa.Column("match_signals", postgresql.JSONB()),
    )
    op.add_column(
        "acquisition_revisions",
        sa.Column("source_published_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "acquisition_revisions",
        sa.Column("source_updated_at", sa.DateTime(timezone=True)),
    )
    op.create_foreign_key(
        "fk_acquisition_items_core_listing",
        "acquisition_items",
        "listings",
        ["core_listing_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_acquisition_items_match_listing",
        "acquisition_items",
        "listings",
        ["match_listing_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_acquisition_items_match_score",
        "acquisition_items",
        "match_score IS NULL OR (match_score >= 0 AND match_score <= 1)",
    )
    op.create_check_constraint(
        "ck_acquisition_items_match_resolution",
        "acquisition_items",
        "match_resolution IS NULL OR match_resolution IN ('new','review','auto_update')",
    )
    op.create_index(
        "ix_acquisition_items_last_seen",
        "acquisition_items",
        ["source_id", "last_seen_at"],
    )
    op.create_index(
        "ix_acquisition_revisions_source_published",
        "acquisition_revisions",
        ["source_published_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_acquisition_revisions_source_published",
        table_name="acquisition_revisions",
    )
    op.drop_index("ix_acquisition_items_last_seen", table_name="acquisition_items")
    op.drop_constraint(
        "ck_acquisition_items_match_resolution",
        "acquisition_items",
        type_="check",
    )
    op.drop_constraint(
        "ck_acquisition_items_match_score", "acquisition_items", type_="check"
    )
    op.drop_constraint(
        "fk_acquisition_items_match_listing",
        "acquisition_items",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_acquisition_items_core_listing",
        "acquisition_items",
        type_="foreignkey",
    )
    for column in (
        "source_updated_at",
        "source_published_at",
    ):
        op.drop_column("acquisition_revisions", column)
    for column in (
        "match_signals",
        "match_resolution",
        "match_score",
        "match_listing_id",
        "core_listing_id",
        "last_seen_at",
        "first_seen_at",
    ):
        op.drop_column("acquisition_items", column)
    op.drop_column("acquisition_sources", "last_complete_reconciliation_at")
    op.drop_column("acquisition_sources", "discovery_watermark")
