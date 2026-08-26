"""Preserve shortlist rows when their listing is deleted.

Revision ID: 20260826_0004
Revises: 20260825_0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260826_0004"
down_revision: str | None = "20260825_0003"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("shortlists_listing_id_fkey", "shortlists", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        "shortlists_listing_id_fkey",
        "shortlists",
        "listings",
        ["listing_id"],
        ["id"],
        ondelete="CASCADE",
        onupdate="RESTRICT",
    )
