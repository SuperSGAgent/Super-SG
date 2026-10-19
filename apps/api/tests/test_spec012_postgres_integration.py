"""Executable SPEC-012 conversation -> normalization -> PostgreSQL -> search coverage."""

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from api.config import settings
from api.domain.conversation import ConversationTurnRequest, ExtractionEnvelope
from api.domain.screening import CriterionKind, CriterionType, ScreeningCriterion
from api.domain.search import CandidateEligibility, GeoCircle, ListingSearchRequest
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    PropertyGeoFact,
    Unit,
)
from api.services.conversation import process_turn
from api.services.search import search_listings


def _migrations():
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    return [
        revision.module
        for revision in reversed(
            list(script.walk_revisions(base="base", head="20261019_0037"))
        )
    ]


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
        search = search_listings(session, ListingSearchRequest(criteria=(), limit=50))
        assert any(item.listing_id == listing.id for item in search.listings)


def test_projection_recalls_beyond_legacy_limit_and_paginates_stably(
    postgres_engine: Engine,
) -> None:
    source_id = uuid.uuid4()
    cheap_listing_id: uuid.UUID | None = None
    missing_listing_id: uuid.UUID | None = None
    now = datetime.now(UTC)
    with Session(postgres_engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source_id,
                source_type="property_portal",
                platform=f"m05-{source_id}",
                name="M05 integration source",
            )
        )
        for index in range(76):
            listing_id = uuid.uuid4()
            observation_id = uuid.uuid4()
            rent = None if index == 75 else Decimal("1500" if index == 74 else "4000")
            status = "MISSING" if rent is None else "PRESENT"
            session.add(
                Listing(
                    id=listing_id,
                    source_id=source_id,
                    external_listing_id=f"m05-{index:03d}",
                    listing_type="room",
                    status="active",
                    publication_status="published",
                    published_at=now - timedelta(minutes=index),
                    asking_rent=rent,
                    currency="SGD",
                )
            )
            session.add(
                ListingObservation(
                    id=observation_id,
                    listing_id=listing_id,
                    observed_at=now + timedelta(seconds=index),
                    asking_rent=rent,
                    currency="SGD",
                    title=f"M05 listing {index:03d}",
                    normalization_rule_set_version="spec-002-v1",
                    source_provenance="approved",
                    normalization_metadata={
                        "fields": {
                            "monthly_rent_sgd": {
                                "status": status,
                                "rule_id": "m05.integration.rent.v1",
                            }
                        }
                    },
                )
            )
            if index == 74:
                cheap_listing_id = listing_id
            if index == 75:
                missing_listing_id = listing_id

    criterion = ScreeningCriterion(
        criterion_id="budget",
        kind=CriterionKind.HARD,
        type=CriterionType.MAX_MONTHLY_RENT_SGD,
        target=Decimal(2000),
    )
    with Session(postgres_engine) as session:
        filtered = search_listings(
            session,
            ListingSearchRequest(criteria=(criterion,), limit=10),
        )
        assert cheap_listing_id in {item.listing_id for item in filtered.listings}
        missing = next(
            item for item in filtered.listings if item.listing_id == missing_listing_id
        )
        assert missing.eligibility == CandidateEligibility.NEEDS_CONFIRMATION
        assert filtered.rejected_total >= 74

        first = search_listings(session, ListingSearchRequest(limit=20))
        second = search_listings(session, ListingSearchRequest(limit=20))
        assert [item.listing_id for item in first.listings] == [
            item.listing_id for item in second.listings
        ]
        seen = {item.listing_id for item in first.listings}
        cursor = first.next_cursor
        while cursor:
            page = search_listings(
                session, ListingSearchRequest(limit=20, cursor=cursor)
            )
            page_ids = {item.listing_id for item in page.listings}
            assert seen.isdisjoint(page_ids)
            seen.update(page_ids)
            cursor = page.next_cursor
        assert len(seen) == first.total

        archived = session.get(Listing, cheap_listing_id)
        assert archived is not None
        archived.publication_status = "archived"
        session.commit()
        hidden = search_listings(
            session,
            ListingSearchRequest(criteria=(criterion,), limit=10),
        )
        assert cheap_listing_id not in {item.listing_id for item in hidden.listings}


def test_postgis_radius_search_uses_approved_coordinates(
    postgres_engine: Engine,
) -> None:
    source_id = uuid.uuid4()
    near_id = uuid.uuid4()
    now = datetime.now(UTC)
    with Session(postgres_engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source_id,
                source_type="property_portal",
                platform=f"geo-{source_id}",
                name="M05 geo source",
            )
        )
        for name, latitude, longitude, listing_id in (
            ("Toa Payoh", Decimal("1.334300"), Decimal("103.856300"), near_id),
            ("Jurong", Decimal("1.332900"), Decimal("103.743600"), uuid.uuid4()),
        ):
            property_record = Property(
                name=name,
                property_type="hdb_block",
                address=name,
                latitude=latitude,
                longitude=longitude,
            )
            unit = Unit(property=property_record)
            session.add(
                Listing(
                    id=listing_id,
                    unit=unit,
                    source_id=source_id,
                    external_listing_id=f"geo-{name}",
                    listing_type="room",
                    status="active",
                    publication_status="published",
                    published_at=now,
                    asking_rent=Decimal(1500),
                    currency="SGD",
                    observations=[
                        ListingObservation(
                            observed_at=now,
                            asking_rent=Decimal(1500),
                            currency="SGD",
                            title=name,
                            normalization_rule_set_version="spec-002-v1",
                            source_provenance="approved",
                            normalization_metadata={"fields": {}},
                        )
                    ],
                )
            )

    with Session(postgres_engine) as session:
        near_property = session.scalar(select(Property).where(Property.name == "Toa Payoh"))
        # Fixture coordinates are explicitly audited, never inferred from an area label.
        session.add(PropertyGeoFact(property_id=near_property.id, revision=1, is_current=True,
            query_text="Toa Payoh fixture", standardized_address="Toa Payoh", latitude=near_property.latitude, longitude=near_property.longitude,
            precision="manual", provider="manual", provider_version="admin-v1", ambiguous=False,
            candidates=[], resolved_at=now, expires_at=now + timedelta(days=1),
            manual_actor="integration-test", manual_reason="Explicit synthetic geo fixture"))
        session.flush()
        result = search_listings(
            session,
            ListingSearchRequest(
                geo_circle=GeoCircle(
                    latitude=Decimal("1.334300"),
                    longitude=Decimal("103.856300"),
                    radius_m=2_000,
                ),
                limit=20,
            ),
        )
        assert near_id in {item.listing_id for item in result.listings}
        assert all(item.address != "Jurong" for item in result.listings)
