"""Catalog identity must detect edits invisible to the old count:max watermark."""

from sqlalchemy import text
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine as db_engine
from test_rental_constraint_fidelity_postgres import inventory as existing_inventory

from api.services.search import _projection_metadata

engine = db_engine
inventory = existing_inventory


def test_same_count_and_timestamp_edit_changes_catalog_fingerprint(inventory):
    with Session(inventory) as session:
        before = _projection_metadata(session)
        latest = session.scalar(
            text("select max(projected_at) from listing_search_documents")
        )
        row = session.scalar(
            text(
                "select listing_id from listing_search_documents order by listing_id limit 1"
            )
        )
        session.execute(
            text(
                "update listing_search_documents set title=coalesce(title,'') || ' catalog-test' where listing_id=:id"
            ),
            {"id": row},
        )
        after = _projection_metadata(session)
        assert after.document_count == before.document_count
        assert (
            session.scalar(
                text("select max(projected_at) from listing_search_documents")
            )
            == latest
        )
        assert after.catalog_revision != before.catalog_revision
        session.rollback()
