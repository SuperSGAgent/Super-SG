"""Version the strict persisted selection-advice JSON contract.

Revision ID: 20261020_0044
Revises: 20261020_0043
"""

import sqlalchemy as sa

from alembic import op

revision = "20261020_0044"
down_revision = "20261020_0043"
branch_labels = None
depends_on = None


def upgrade():
    # No new table or rewrite of historical recommendations.
    pass


def downgrade():
    if op.get_bind().scalar(
        sa.text("""
        SELECT EXISTS(SELECT 1 FROM rental_recommendation_snapshots
            WHERE response_payload ? 'selection_advice')
    """)
    ):
        raise RuntimeError("Cannot downgrade persisted strict selection-advice JSON")
