"""Replace PropertyGuru RSS with the rights-cleared 99.co file importer.

Revision ID: 20260915_0034
Revises: 20260915_0033
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260915_0034"
down_revision: str | None = "20260915_0033"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Never discard historical evidence. Empty PropertyGuru upload sources can be
    # removed; non-empty installations retain a disabled, explicitly retired row.
    op.get_bind().exec_driver_sql("""
        UPDATE acquisition_sources source SET
          enabled=false, schedule_enabled=false,
          next_incremental_at=NULL, next_reconciliation_at=NULL,
          configuration=source.configuration ||
            '{"retired":true,"retiredReason":"propertyguru_import_removed"}'::jsonb,
          updated_at=now()
        WHERE source.adapter_key='propertyguru_rss'
    """)
    op.get_bind().exec_driver_sql("""
        DELETE FROM acquisition_sources source
        WHERE source.adapter_key='propertyguru_rss'
          AND NOT EXISTS (SELECT 1 FROM acquisition_jobs job WHERE job.source_id=source.id)
          AND NOT EXISTS (SELECT 1 FROM acquisition_items item WHERE item.source_id=source.id)
    """)
    op.get_bind().exec_driver_sql("""
        INSERT INTO acquisition_sources(
          name, adapter_key, allowed_domain, configuration, enabled, schedule_enabled,
          incremental_interval_minutes, reconciliation_interval_hours
        ) VALUES (
          '99.co (authorized import)', '99co_authorized', 'www.99.co',
          '{"adapterVersion":"1.0.0","parserVersion":"99co-authorized-v1",'
          '"startUrl":"https://www.99.co/","executorMode":"http",'
          '"importOnly":true,"localOnly":true,"authorizedOnly":true}'::jsonb,
          true, false, 60, 24
        )
        ON CONFLICT (adapter_key, name) DO UPDATE SET
          allowed_domain=EXCLUDED.allowed_domain,
          configuration=EXCLUDED.configuration,
          enabled=true, schedule_enabled=false,
          next_incremental_at=NULL, next_reconciliation_at=NULL,
          updated_at=now()
    """)


def downgrade() -> None:
    op.get_bind().exec_driver_sql("""
        DELETE FROM acquisition_sources source
        WHERE source.adapter_key='99co_authorized'
          AND source.name='99.co (authorized import)'
          AND NOT EXISTS (SELECT 1 FROM acquisition_jobs job WHERE job.source_id=source.id)
          AND NOT EXISTS (SELECT 1 FROM acquisition_items item WHERE item.source_id=source.id)
    """)
