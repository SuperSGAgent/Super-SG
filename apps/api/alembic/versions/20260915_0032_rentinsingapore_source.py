"""Register the local-only RentInSingapore public-page source.

Revision ID: 20260915_0032
Revises: 20260915_0031
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260915_0032"
down_revision: str | None = "20260915_0031"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        INSERT INTO acquisition_sources(
          name, adapter_key, allowed_domain, configuration, enabled, schedule_enabled,
          incremental_interval_minutes, reconciliation_interval_hours
        ) VALUES (
          'RentInSingapore (local learning)', 'rentinsingapore',
          'rentinsingapore.com.sg',
          '{"adapterVersion":"1.0.0","parserVersion":"rentinsingapore-html-v2",'
          '"startUrl":"https://rentinsingapore.com.sg/properties-for-rent",'
          '"executorMode":"http","itemLimit":20,"pageLimit":2,'
          '"requestIntervalMs":3000,"localOnly":true}'::jsonb,
          true, false, 60, 24
        )
        ON CONFLICT (adapter_key, name) DO UPDATE SET
          allowed_domain=EXCLUDED.allowed_domain,
          configuration=EXCLUDED.configuration,
          enabled=true,
          schedule_enabled=false,
          next_incremental_at=NULL,
          next_reconciliation_at=NULL,
          updated_at=now()
    """)


def downgrade() -> None:
    # Preserve any source with collected evidence; only remove an unused seed.
    op.get_bind().exec_driver_sql("""
        DELETE FROM acquisition_sources source
        WHERE source.adapter_key='rentinsingapore'
          AND source.name='RentInSingapore (local learning)'
          AND NOT EXISTS (
            SELECT 1 FROM acquisition_jobs job WHERE job.source_id=source.id
          )
    """)
