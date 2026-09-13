"""Activate source-bounded listing evidence parser v5.

Revision ID: 20260913_0020
Revises: 20260913_0019
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260913_0020"
down_revision: str | None = "20260913_0019"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF to_regclass('acquisition_sources') IS NOT NULL THEN
            UPDATE acquisition_sources
            SET configuration=jsonb_set(
              COALESCE(configuration, '{}'::jsonb),
              '{parserVersion}', '"shichengzufang-html-v5"'::jsonb, true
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
              '{parserVersion}', '"shichengzufang-html-v4"'::jsonb, true
            ), updated_at=now()
            WHERE adapter_key='shichengzufang'
              AND configuration->>'parserVersion'='shichengzufang-html-v5';
          END IF;
        END $$
    """)
