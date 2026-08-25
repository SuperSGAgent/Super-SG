from api.persistence.models import Base, Shortlist


def test_shortlist_table_exists_with_expected_columns() -> None:
    assert "shortlists" in Base.metadata.tables
    columns = {c.name for c in Shortlist.__table__.columns}
    assert {"id", "user_id", "listing_id", "created_at", "updated_at"} <= columns


def test_shortlist_user_listing_unique_constraint() -> None:
    constraints = {
        c.name: c for c in Shortlist.__table__.constraints if hasattr(c, "name") and c.name
    }
    assert "uq_shortlists_user_listing" in constraints
    cols = [c.name for c in constraints["uq_shortlists_user_listing"].columns]
    assert sorted(cols) == ["listing_id", "user_id"]


def test_shortlist_listing_fk_cascades_on_delete() -> None:
    fk = next(iter(Shortlist.__table__.c.listing_id.foreign_keys))
    assert fk.ondelete == "CASCADE"
    assert fk.onupdate == "RESTRICT"


def test_shortlist_user_id_is_not_nullable() -> None:
    assert Shortlist.__table__.c.user_id.nullable is False


def test_shortlist_user_id_index_exists() -> None:
    indexes = {idx.name for idx in Shortlist.__table__.indexes}
    assert "ix_shortlists_user_id" in indexes


def test_shortlist_listing_fk_references_listings_table() -> None:
    fk = next(iter(Shortlist.__table__.c.listing_id.foreign_keys))
    assert fk.column.table.name == "listings"
    assert fk.column.name == "id"
