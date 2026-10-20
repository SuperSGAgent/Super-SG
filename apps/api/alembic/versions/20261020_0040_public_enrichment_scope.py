"""Activate public evidence jobs without sharing private route scope.

Revision ID: 20261020_0040
Revises: 20261020_0039
"""

from alembic import op

revision = "20261020_0040"
down_revision = "20261020_0039"
branch_labels = None
depends_on = None


def upgrade():
    op.create_check_constraint(
        "ck_advisor_enrichment_scope",
        "advisor_enrichment_outbox",
        "(kind='route' AND batch_id IS NOT NULL AND listing_id IS NOT NULL) OR "
        "(kind IN ('geo','poi') AND batch_id IS NULL AND listing_id IS NOT NULL AND property_id IS NOT NULL AND cache_id IS NULL)",
    )
    op.execute(
        "CREATE INDEX ix_public_enrichment_pending ON advisor_enrichment_outbox (kind,available_at) WHERE kind IN ('geo','poi') AND status IN ('queued','running')"
    )


def downgrade():
    op.drop_index(
        "ix_public_enrichment_pending", table_name="advisor_enrichment_outbox"
    )
    op.drop_constraint(
        "ck_advisor_enrichment_scope", "advisor_enrichment_outbox", type_="check"
    )
