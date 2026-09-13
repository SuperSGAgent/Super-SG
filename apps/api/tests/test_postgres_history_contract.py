"""PostgreSQL integration coverage for SPEC-001 history guarantees."""

import importlib.util
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session

from api.domain.listings import ObservationCreate
from api.domain.normalization import NormalizeListingRequest, RawListingFields, RawRent
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)
from api.services.listings import record_listing_observation
from api.services.normalization import normalize_single_listing


def _load_migrations():
    versions = Path(__file__).parents[1] / "alembic" / "versions"
    modules = []
    for name in (
        "20260822_0001_listing_foundation.py",
        "20260823_0002_listing_normalization.py",
        "20260909_0006_admin_publication_workflow.py",
        "20260913_0018_listing_matching_facts.py",
    ):
        spec = importlib.util.spec_from_file_location(name, versions / name)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules.append(module)
    return modules


@pytest.fixture(scope="module")
def postgres_engine() -> Iterator[Engine]:
    database_url = os.getenv(
        "TEST_DATABASE_URL",
        os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://postgres:postgres@127.0.0.1:54322/postgres",
        ),
    ).replace("postgresql://", "postgresql+psycopg://", 1)
    admin_engine = create_engine(database_url, connect_args={"connect_timeout": 2})
    schema = f"spec_001_test_{uuid.uuid4().hex}"

    try:
        with admin_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    except OperationalError as error:
        admin_engine.dispose()
        pytest.fail(f"PostgreSQL integration database is required: {error}")

    engine = create_engine(
        database_url,
        connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 2},
    )
    try:
        with engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                for migration in _load_migrations():
                    migration.upgrade()
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()


@pytest.fixture
def listing_with_observation(postgres_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    source_id = uuid.uuid4()
    listing_id = uuid.uuid4()
    observation_id = uuid.uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source_id,
                source_type="property_portal",
                platform=str(source_id),
                name=str(source_id),
            )
        )
        session.add(
            Listing(
                id=listing_id,
                source_id=source_id,
                listing_type="whole_unit",
                asking_rent=Decimal("4500.00"),
                currency="SGD",
                status="active",
            )
        )
        session.add(
            ListingObservation(
                id=observation_id,
                listing_id=listing_id,
                observed_at=datetime.now(UTC),
                asking_rent=Decimal("4500.00"),
                currency="SGD",
                status="active",
            )
        )
    return listing_id, observation_id


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE listing_observations SET status = 'unavailable' WHERE id = :id",
        "DELETE FROM listing_observations WHERE id = :id",
    ],
)
def test_observation_trigger_rejects_update_and_delete(
    postgres_engine: Engine,
    listing_with_observation: tuple[uuid.UUID, uuid.UUID],
    statement: str,
) -> None:
    _, observation_id = listing_with_observation
    with Session(postgres_engine) as session:
        with pytest.raises(DBAPIError, match="listing observations are immutable"):
            session.execute(text(statement), {"id": observation_id})
            session.commit()
        session.rollback()

    with Session(postgres_engine) as session:
        assert session.get(ListingObservation, observation_id) is not None


def test_database_restricts_deleting_listing_with_history(
    postgres_engine: Engine,
    listing_with_observation: tuple[uuid.UUID, uuid.UUID],
) -> None:
    listing_id, _ = listing_with_observation
    with Session(postgres_engine) as session:
        with pytest.raises(IntegrityError):
            session.execute(
                text("DELETE FROM listings WHERE id = :id"), {"id": listing_id}
            )
            session.commit()
        session.rollback()

    with Session(postgres_engine) as session:
        assert session.get(Listing, listing_id) is not None


def test_cache_and_observation_roll_back_together_on_database_failure(
    postgres_engine: Engine,
    listing_with_observation: tuple[uuid.UUID, uuid.UUID],
) -> None:
    listing_id, _ = listing_with_observation
    with postgres_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE FUNCTION fail_test_observation_insert()
                RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                  RAISE EXCEPTION 'forced observation insert failure';
                END;
                $$
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TRIGGER fail_test_observation_insert
                BEFORE INSERT ON listing_observations
                FOR EACH ROW EXECUTE FUNCTION fail_test_observation_insert()
                """
            )
        )

    try:
        with (
            pytest.raises(DBAPIError, match="forced observation insert failure"),
            Session(postgres_engine) as session,
            session.begin(),
        ):
            record_listing_observation(
                session,
                listing_id,
                ObservationCreate(
                    observed_at=datetime.now(UTC),
                    asking_rent=Decimal("4300.00"),
                    currency="SGD",
                    status="unavailable",
                ),
            )
    finally:
        with postgres_engine.begin() as connection:
            connection.execute(
                text(
                    "DROP TRIGGER fail_test_observation_insert "
                    "ON listing_observations"
                )
            )
            connection.execute(text("DROP FUNCTION fail_test_observation_insert()"))

    with Session(postgres_engine) as session:
        listing = session.get_one(Listing, listing_id)
        observation_count = session.scalar(
            select(func.count(ListingObservation.id)).where(
                ListingObservation.listing_id == listing_id
            )
        )
        assert listing.asking_rent == Decimal("4500.00")
        assert listing.status == "active"
        assert observation_count == 1


def test_distinct_sources_may_reuse_the_same_external_listing_id(
    postgres_engine: Engine,
) -> None:
    external_listing_id = "shared-external-id"
    source_ids = [uuid.uuid4(), uuid.uuid4()]
    listing_ids = [uuid.uuid4(), uuid.uuid4()]
    with Session(postgres_engine) as session, session.begin():
        session.add_all(
            [
                ListingSource(
                    id=source_id,
                    source_type="manual",
                    platform=None,
                    name=f"Manual source {index}",
                )
                for index, source_id in enumerate(source_ids)
            ]
        )
        session.add_all(
            [
                Listing(
                    id=listing_id,
                    source_id=source_id,
                    external_listing_id=external_listing_id,
                    listing_type="whole_unit",
                )
                for listing_id, source_id in zip(
                    listing_ids, source_ids, strict=True
                )
            ]
        )

    with Session(postgres_engine) as session:
        assert session.scalar(
            select(func.count(Listing.id)).where(
                Listing.external_listing_id == external_listing_id
            )
        ) == 2


def test_single_listing_normalization_records_independent_identities(
    postgres_engine: Engine,
) -> None:
    source_id = uuid.uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source_id,
                source_type="property_portal",
                platform="approved.example",
                name="Approved example",
            )
        )
    request = NormalizeListingRequest(
        source_id=source_id,
        source_provenance="approved",
        external_listing_id="external-1",
        observed_at=datetime(2026, 8, 23, tzinfo=UTC),
        fields=RawListingFields(
            property_address="1 Example Road",
            monthly_rent_sgd=RawRent(amount="4500"),
            bedrooms=2,
            availability_text="Immediate",
            max_occupants=2,
            property_type="HDB",
            furnished_status="furnished",
        ),
    )

    with Session(postgres_engine) as session, session.begin():
        result = normalize_single_listing(session, request)

    assert result.outcome == "RECORDED"
    assert len(
        {
            result.identity.property_id,
            result.identity.unit_id,
            result.identity.listing_id,
            result.observation_id,
        }
    ) == 4
    assert result.identity.entity_resolution_claimed is False
    with Session(postgres_engine) as session:
        observation = session.get_one(ListingObservation, result.observation_id)
        listing = session.get_one(Listing, result.identity.listing_id)
        property_entity = session.get_one(Property, result.identity.property_id)
        assert observation.raw_inline_payload is None
        assert observation.normalization_rule_set_version == "spec-002-v1"
        assert observation.source_provenance == "approved"
        assert listing.asking_rent == Decimal(4500)
        assert observation.availability_text == "Immediate"
        assert observation.max_occupants == 2
        assert observation.furnishing == "furnished"
        assert property_entity.property_type == "hdb_block"


def test_normalization_rejection_has_no_side_effects(postgres_engine: Engine) -> None:
    before = {}
    with Session(postgres_engine) as session:
        for model in (Property, Unit, Listing, ListingObservation):
            before[model] = session.scalar(select(func.count(model.id)))

    with Session(postgres_engine) as session, session.begin():
        result = normalize_single_listing(
            session,
            NormalizeListingRequest(
                source_id=uuid.uuid4(),
                source_provenance="user_provided",
                observed_at=datetime(2026, 8, 23, tzinfo=UTC),
                fields=RawListingFields(property_address="1 Example Road"),
            ),
        )

    assert result.outcome == "REJECTED"
    assert result.request_issues[0].code == "SOURCE.NOT_FOUND"
    with Session(postgres_engine) as session:
        for model in (Property, Unit, Listing, ListingObservation):
            assert session.scalar(select(func.count(model.id))) == before[model]


def test_unchanged_listing_content_still_appends_an_observation(
    postgres_engine: Engine,
    listing_with_observation: tuple[uuid.UUID, uuid.UUID],
) -> None:
    listing_id, _ = listing_with_observation
    unchanged = ObservationCreate(
        observed_at=datetime.now(UTC),
        asking_rent=Decimal("4500.00"),
        currency="SGD",
        status="active",
    )
    with Session(postgres_engine) as session, session.begin():
        record_listing_observation(session, listing_id, unchanged)
    with Session(postgres_engine) as session, session.begin():
        record_listing_observation(session, listing_id, unchanged)

    with Session(postgres_engine) as session:
        assert session.scalar(
            select(func.count(ListingObservation.id)).where(
                ListingObservation.listing_id == listing_id
            )
        ) == 3
        listing = session.get_one(Listing, listing_id)
        assert listing.asking_rent == Decimal("4500.00")
        assert listing.status == "active"


def test_duplicate_observed_at_has_deterministic_ordering(
    postgres_engine: Engine,
    listing_with_observation: tuple[uuid.UUID, uuid.UUID],
) -> None:
    listing_id, _ = listing_with_observation
    observed_at = datetime(2026, 8, 22, tzinfo=UTC)
    created_at = datetime(2026, 8, 22, 1, tzinfo=UTC)
    ids = [uuid.UUID(int=1), uuid.UUID(int=2), uuid.UUID(int=3)]
    with Session(postgres_engine) as session, session.begin():
        session.add_all(
            [
                ListingObservation(
                    id=ids[0],
                    listing_id=listing_id,
                    observed_at=observed_at,
                    created_at=created_at,
                ),
                ListingObservation(
                    id=ids[1],
                    listing_id=listing_id,
                    observed_at=observed_at,
                    created_at=created_at,
                ),
                ListingObservation(
                    id=ids[2],
                    listing_id=listing_id,
                    observed_at=observed_at,
                    created_at=created_at + timedelta(seconds=1),
                ),
            ]
        )

    with Session(postgres_engine) as session:
        ordered_ids = session.scalars(
            select(ListingObservation.id)
            .where(
                ListingObservation.listing_id == listing_id,
                ListingObservation.observed_at == observed_at,
            )
            .order_by(
                ListingObservation.observed_at.desc(),
                ListingObservation.created_at.desc(),
                ListingObservation.id.desc(),
            )
        ).all()
        assert ordered_ids == [ids[2], ids[1], ids[0]]
