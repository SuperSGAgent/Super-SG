"""Retire the 99.co import source while preserving acquisition evidence.

Revision ID: 20260915_0035
Revises: 20260915_0034
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260915_0035"
down_revision: str | None = "20260915_0034"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        UPDATE acquisition_sources source SET
          enabled=false,
          schedule_enabled=false,
          next_incremental_at=NULL,
          next_reconciliation_at=NULL,
          configuration=source.configuration ||
            '{"retired":true,"retiredReason":"direct_sources_only"}'::jsonb,
          updated_at=now()
        WHERE source.adapter_key='99co_authorized'
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        UPDATE acquisition_sources source SET
          enabled=true,
          configuration=(source.configuration - 'retired' - 'retiredReason'),
          updated_at=now()
        WHERE source.adapter_key='99co_authorized'
    """)
