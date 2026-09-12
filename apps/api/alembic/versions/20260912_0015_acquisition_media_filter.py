"""Allow auditable filtering of irrelevant acquisition media.

Revision ID: 20260912_0015
Revises: 20260911_0014
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260912_0015"
down_revision: str | None = "20260911_0014"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_acquisition_media_status", "acquisition_media", type_="check"
    )
    op.create_check_constraint(
        "ck_acquisition_media_status",
        "acquisition_media",
        "status IN ('staged','promoted','failed','filtered')",
    )


def downgrade() -> None:
    op.execute("UPDATE acquisition_media SET status='failed' WHERE status='filtered'")
    op.drop_constraint(
        "ck_acquisition_media_status", "acquisition_media", type_="check"
    )
    op.create_check_constraint(
        "ck_acquisition_media_status",
        "acquisition_media",
        "status IN ('staged','promoted','failed')",
    )
