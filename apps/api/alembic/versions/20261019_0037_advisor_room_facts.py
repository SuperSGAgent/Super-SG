"""Add evidence-bound nullable room facts for SPEC-045.

Revision ID: 20261019_0037
Revises: 20261011_0036
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261019_0037"
down_revision: str | None = "20261011_0036"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

ROOM_FACTS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("landlord_resident", sa.Boolean()),
    ("two_occupants_allowed", sa.Boolean()),
    ("two_occupant_rent_sgd", sa.Numeric(12, 2)),
    ("utilities_included", sa.Boolean()),
    ("cooking_allowed", sa.Boolean()),
    ("private_bathroom", sa.Boolean()),
)


def upgrade() -> None:
    for name, type_ in ROOM_FACTS:
        op.add_column("listing_observations", sa.Column(name, type_, nullable=True))
        op.add_column("listing_search_documents", sa.Column(name, type_, nullable=True))
    op.create_check_constraint(
        "ck_listing_observations_two_occupant_rent",
        "listing_observations",
        "two_occupant_rent_sgd IS NULL OR two_occupant_rent_sgd > 0",
    )
    # The existing projection function is the authority for choosing the latest
    # observation. This trigger copies only its six new typed fields; it neither
    # rewrites historical observations nor rebuilds old documents during upgrade.
    op.execute(
        """
        CREATE FUNCTION copy_room_facts_to_search_document()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE selected listing_observations%ROWTYPE;
        BEGIN
          SELECT * INTO selected
          FROM listing_observations WHERE id = NEW.observation_id;
          NEW.landlord_resident := selected.landlord_resident;
          NEW.two_occupants_allowed := selected.two_occupants_allowed;
          NEW.two_occupant_rent_sgd := selected.two_occupant_rent_sgd;
          NEW.utilities_included := selected.utilities_included;
          NEW.cooking_allowed := selected.cooking_allowed;
          NEW.private_bathroom := selected.private_bathroom;
          RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER tr_copy_room_facts_to_search_document
        BEFORE INSERT OR UPDATE ON listing_search_documents
        FOR EACH ROW EXECUTE FUNCTION copy_room_facts_to_search_document()
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS tr_copy_room_facts_to_search_document "
        "ON listing_search_documents"
    )
    op.execute("DROP FUNCTION IF EXISTS copy_room_facts_to_search_document()")
    op.drop_constraint(
        "ck_listing_observations_two_occupant_rent",
        "listing_observations",
        type_="check",
    )
    for name, _ in reversed(ROOM_FACTS):
        op.drop_column("listing_search_documents", name)
        op.drop_column("listing_observations", name)
