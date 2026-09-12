"""Pin the deterministic Shichengzufang adapter revision.

Revision ID: 20260912_0017
Revises: 20260912_0016
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260912_0017"
down_revision: str | None = "20260912_0016"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
        UPDATE acquisition_sources
        SET configuration=jsonb_set(
          COALESCE(configuration, '{}'::jsonb),
          '{adapterVersion}', '"1.1.0"'::jsonb, true
        ), updated_at=now()
        WHERE adapter_key='shichengzufang'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE acquisition_sources
        SET configuration=jsonb_set(
          COALESCE(configuration, '{}'::jsonb),
          '{adapterVersion}', '"1.0.0"'::jsonb, true
        ), updated_at=now()
        WHERE adapter_key='shichengzufang'
          AND configuration->>'adapterVersion'='1.1.0'
    """)
