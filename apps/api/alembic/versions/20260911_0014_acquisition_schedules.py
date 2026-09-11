"""Add per-source continuous acquisition schedules.

Revision ID: 20260911_0014
Revises: 20260911_0013
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260911_0014"
down_revision: str | None = "20260911_0013"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "acquisition_sources",
        sa.Column(
            "schedule_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "acquisition_sources",
        sa.Column(
            "incremental_interval_minutes",
            sa.Integer(),
            nullable=False,
            server_default="30",
        ),
    )
    op.add_column(
        "acquisition_sources",
        sa.Column(
            "reconciliation_interval_hours",
            sa.Integer(),
            nullable=False,
            server_default="24",
        ),
    )
    op.add_column(
        "acquisition_sources",
        sa.Column("next_incremental_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "acquisition_sources",
        sa.Column("next_reconciliation_at", sa.DateTime(timezone=True)),
    )
    op.create_check_constraint(
        "ck_acquisition_sources_incremental_interval",
        "acquisition_sources",
        "incremental_interval_minutes BETWEEN 15 AND 1440",
    )
    op.create_check_constraint(
        "ck_acquisition_sources_reconciliation_interval",
        "acquisition_sources",
        "reconciliation_interval_hours BETWEEN 6 AND 168",
    )
    op.create_index(
        "ix_acquisition_sources_schedule",
        "acquisition_sources",
        ["schedule_enabled", "next_incremental_at", "next_reconciliation_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_acquisition_sources_schedule", table_name="acquisition_sources")
    op.drop_constraint(
        "ck_acquisition_sources_reconciliation_interval",
        "acquisition_sources",
        type_="check",
    )
    op.drop_constraint(
        "ck_acquisition_sources_incremental_interval",
        "acquisition_sources",
        type_="check",
    )
    for column in (
        "next_reconciliation_at",
        "next_incremental_at",
        "reconciliation_interval_hours",
        "incremental_interval_minutes",
        "schedule_enabled",
    ):
        op.drop_column("acquisition_sources", column)
