"""A precomputed read must be equivalent, source-fenced and read-only."""

from datetime import timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine as legacy_engine
from test_rental_constraint_fidelity_postgres import inventory

from api.persistence.models import (
    ListingEvidenceProjection,
    ListingObservation,
    ListingSearchDocument,
)
from api.services import evidence_projection as projection

__all__ = ["engine", "inventory"]


@pytest.fixture(scope="module")
def engine():
    for db in legacy_engine.__wrapped__():
        migration = ScriptDirectory(str(Path(__file__).parents[1] / "alembic")).get_revision("20261025_0052").module
        with db.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        yield db


def test_precomputed_facts_match_parser_and_a_hot_read_never_parses_or_writes(inventory, monkeypatch):
    with Session(inventory) as session:
        docs = list(session.scalars(select(ListingSearchDocument).limit(3)))
        cold = projection.load_bundles(session, docs)
        assert session.info["evidence_projection_stats"]["misses"] == 3
        projection.precompute(session)
        monkeypatch.setattr(projection, "parse", lambda value: (_ for _ in ()).throw(AssertionError("hot parser called")))
        hot = projection.load_bundles(session, docs)
        assert {k:v["facts"] for k,v in hot.items()} == {k:v["facts"] for k,v in cold.items()}
        assert {k:v["location_texts"] for k,v in hot.items()} == {k:v["location_texts"] for k,v in cold.items()}
        assert session.info["evidence_projection_stats"]["hits"] == 3
        session.rollback()


def test_source_or_parser_change_never_serves_stale_derived_facts(inventory, monkeypatch):
    with Session(inventory) as session:
        doc = session.scalars(select(ListingSearchDocument).limit(1)).one()
        projection.precompute(session, doc.listing_id)
        original = projection.load_bundles(session, [doc])
        observation = session.get(ListingObservation, doc.observation_id)
        copied = {c.key:getattr(observation,c.key) for c in ListingObservation.__table__.columns if c.key not in {"id","created_at"}}
        copied.update(lease_term="6 months", observed_at=observation.observed_at + timedelta(seconds=1))
        session.add(ListingObservation(**copied))
        session.flush()
        session.refresh(doc)
        changed = projection.load_bundles(session, [doc])
        assert changed[doc.listing_id]["facts"]["lease_months"] == [6]
        assert changed != original
        monkeypatch.setattr(projection, "PARSER_VERSION", "new-parser")
        projection.load_bundles(session, [doc])
        assert session.info["evidence_projection_stats"]["misses"] == 2
        session.rollback()


def test_read_only_transaction_can_use_or_miss_projection_without_side_effects(inventory):
    with Session(inventory) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        docs = list(session.scalars(select(ListingSearchDocument).limit(2)))
        assert len(projection.load_bundles(session, docs)) == 2
        assert not session.new and not session.dirty
        session.rollback()


def test_corrupt_projection_falls_back_to_same_source_without_rewriting_it(inventory):
    with Session(inventory) as session:
        doc = session.scalars(select(ListingSearchDocument).limit(1)).one()
        projection.precompute(session, doc.listing_id)
        row = session.get(ListingEvidenceProjection, doc.observation_id)
        row.payload = {"facts": {"invented_field": True}}
        session.flush()
        result = projection.load_bundles(session, [doc])
        assert "invented_field" not in result[doc.listing_id]["facts"]
        assert row.payload == {"facts": {"invented_field": True}}
        session.rollback()


def test_source_access_projection_is_a_hot_read_not_a_silent_cache_miss(inventory, monkeypatch):
    from api.domain.reference_points import ReferencePoint
    point = ReferencePoint("Bendemeer MRT", "Bendemeer MRT", "advertised_station", "description", 8.0, "8分钟到明地迷亚站")
    monkeypatch.setattr(projection, "origin_reference_points", lambda *a, **kw: (point,))
    with Session(inventory) as session:
        docs = list(session.scalars(select(ListingSearchDocument).limit(3)))
        projection.precompute(session)
        monkeypatch.setattr(projection, "parse", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("valid reference cache reparsed")))
        hot = projection.load_bundles(session, docs)
        assert session.info["evidence_projection_stats"] == {"hits": 3, "misses": 0}
        for bundle in hot.values():
            assert bundle["origin_points"][0]["advertised_access_minutes"] == 8.0
            assert bundle["origin_points"][0]["source_quote"] == point.source_quote
        session.rollback()


def test_reference_projection_compatibility_rejects_corrupt_access_evidence():
    old = {"query": "A MRT", "label": "A", "basis": "advertised_station", "source_field": "description"}
    assert projection.valid_origin_points([old])
    assert projection.valid_origin_points([old | {"advertised_access_minutes": 8, "source_quote": "source"}])
    for value in ("8", True, -1, float("inf"), float("nan")):
        assert not projection.valid_origin_points([old | {"advertised_access_minutes": value}])
    assert not projection.valid_origin_points([old | {"source_quote": 123}])
    assert not projection.valid_origin_points([old | {"unknown": "field"}])
