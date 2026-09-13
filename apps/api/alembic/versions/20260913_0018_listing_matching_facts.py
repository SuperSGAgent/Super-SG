"""Add explicit listing facts used by matching and administration.

Revision ID: 20260913_0018
Revises: 20260912_0017
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260913_0018"
down_revision: str | None = "20260912_0017"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "listing_observations", sa.Column("availability_text", sa.Text(), nullable=True)
    )
    op.add_column(
        "listing_observations", sa.Column("max_occupants", sa.SmallInteger(), nullable=True)
    )
    op.create_check_constraint(
        "ck_listing_observations_max_occupants",
        "listing_observations",
        "max_occupants IS NULL OR max_occupants BETWEEN 1 AND 99",
    )
    op.execute("""
        DO $$ BEGIN
          IF to_regclass('acquisition_sources') IS NOT NULL THEN
            UPDATE acquisition_sources
            SET configuration=jsonb_set(
              COALESCE(configuration, '{}'::jsonb),
              '{parserVersion}', '"shichengzufang-html-v3"'::jsonb, true
            ), updated_at=now()
            WHERE adapter_key='shichengzufang';
          END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF to_regclass('acquisition_sources') IS NOT NULL THEN
            UPDATE acquisition_sources
            SET configuration=jsonb_set(
              COALESCE(configuration, '{}'::jsonb),
              '{parserVersion}', '"shichengzufang-html-v2"'::jsonb, true
            ), updated_at=now()
            WHERE adapter_key='shichengzufang'
              AND configuration->>'parserVersion'='shichengzufang-html-v3';
          END IF;
        END $$
    """)
    op.drop_constraint(
        "ck_listing_observations_max_occupants",
        "listing_observations",
        type_="check",
    )
    op.drop_column("listing_observations", "max_occupants")
    op.drop_column("listing_observations", "availability_text")
