"""Allow shared-room rental listings.

Revision ID: 20260909_0007
Revises: 20260909_0006
"""

from alembic import op

revision: str = "20260909_0007"
down_revision: str | None = "20260909_0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_constraint("ck_listings_listing_type", "listings", type_="check")
    op.create_check_constraint(
        "ck_listings_listing_type",
        "listings",
        "listing_type IN ('whole_unit','room')",
    )


def downgrade() -> None:
    op.execute(
        "UPDATE listings SET listing_type = 'whole_unit' WHERE listing_type = 'room'"
    )
    op.drop_constraint("ck_listings_listing_type", "listings", type_="check")
    op.create_check_constraint(
        "ck_listings_listing_type", "listings", "listing_type = 'whole_unit'"
    )
