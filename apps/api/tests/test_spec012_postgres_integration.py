"""Executable SPEC-012 conversation -> normalization -> PostgreSQL -> search coverage."""

import importlib.util
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.conversation import ConversationTurnRequest, ExtractionEnvelope
from api.domain.search import ListingSearchRequest
from api.persistence.models import Listing, ListingObservation, ListingSource
from api.services.conversation import process_turn
from api.services.search import search_listings


def _migrations():
    versions = Path(__file__).parents[1] / "alembic" / "versions"
    modules = []
    for name in (
        "20260822_0001_listing_foundation.py",
        "20260823_0002_listing_normalization.py",
        "20260825_0003_shortlist.py",
        "20260826_0004_shortlist_orphan_rows.py",
        "20260907_0005_acquisition_staging.py",
        "20260909_0006_admin_publication_workflow.py",
        "20260909_0007_shared_room_listings.py",
        "20260909_0008_listing_media.py",
        "20260909_0009_media_analysis.py",
        "20260909_0010_media_provenance.py",
        "20260913_0018_listing_matching_facts.py",
    ):
        spec = importlib.util.spec_from_file_location(name, versions / name)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules.append(module)
    return modules


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    url = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://postgres:postgres@127.0.0.1:54322/postgres")
    admin = create_engine(url, connect_args={"connect_timeout": 2})
    schema = f"spec_012_test_{uuid.uuid4().hex}"
    created_roles: list[str] = []
    with admin.begin() as connection:
        for role in ("anon", "authenticated"):
            exists = connection.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
            )
            if not exists:
                connection.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
                created_roles.append(role)
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 2})
    try:
        with engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                for migration in _migrations():
                    migration.upgrade()
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            for role in created_roles:
                connection.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        admin.dispose()


class Provider:
    def extract(self, _message: str) -> ExtractionEnvelope:
        return ExtractionEnvelope(updates={"property_address": "Tampines", "monthly_rent_sgd": {"amount": 3200, "currency": "SGD", "period": "month"}, "bedrooms": 2, "title": "Tampines home"})


def test_conversation_persists_and_reappears_in_search(postgres_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    source_id = uuid.uuid4()
    monkeypatch.setattr(settings, "CONVERSATIONAL_INTAKE_SOURCE_ID", str(source_id))
    monkeypatch.setattr(settings, "CONVERSATION_DRAFT_SIGNING_KEY", "integration-only-signing-key")
    with Session(postgres_engine) as session:
        session.add(ListingSource(id=source_id, source_type="manual", name="Conversational intake"))
        session.commit()
        response = process_turn(session, ConversationTurnRequest(conversation_id=uuid.uuid4(), turn_revision=1, message="save"), Provider(),)
        assert response.action == "SAVED"
        session.commit()
        listing = session.scalar(select(Listing).where(Listing.id == response.result.identity.listing_id))
        assert listing is not None
        assert session.scalar(select(ListingObservation).where(ListingObservation.listing_id == listing.id)) is not None
        search = search_listings(session, ListingSearchRequest(criteria=(), limit=50, rule_set_version="spec-004-v1"))
        assert any(item.listing_id == listing.id for item in search.listings)
