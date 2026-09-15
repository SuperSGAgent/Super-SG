"""Register the local-only Hozuko published-sitemap source.

Revision ID: 20260915_0033
Revises: 20260915_0032
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260915_0033"
down_revision: str | None = "20260915_0032"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql("""
        INSERT INTO acquisition_sources(
          name, adapter_key, allowed_domain, configuration, enabled, schedule_enabled,
          incremental_interval_minutes, reconciliation_interval_hours
        ) VALUES (
          'Hozuko (local learning)', 'hozuko', 'www.hozuko.com',
          '{"adapterVersion":"1.0.0","parserVersion":"hozuko-html-v2",'
          '"startUrl":"https://www.hozuko.com/rental/sitemap/0.xml",'
          '"executorMode":"http","itemLimit":20,"pageLimit":1,'
          '"requestIntervalMs":3000,"localOnly":true,"sitemapOnly":true}'::jsonb,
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
    op.get_bind().exec_driver_sql("""
        DELETE FROM acquisition_sources source
        WHERE source.adapter_key='hozuko'
          AND source.name='Hozuko (local learning)'
          AND NOT EXISTS (
            SELECT 1 FROM acquisition_jobs job WHERE job.source_id=source.id
          )
    """)
