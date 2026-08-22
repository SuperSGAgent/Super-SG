"""PostgreSQL integration coverage for SPEC-001 history guarantees."""

import importlib.util
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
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
from api.persistence.models import Listing, ListingObservation, ListingSource
from api.services.listings import record_listing_observation


def _load_foundation_migration():
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260822_0001_listing_foundation.py"
    )
    spec = importlib.util.spec_from_file_location("listing_foundation", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    except OperationalError:
        admin_engine.dispose()
        pytest.skip("PostgreSQL integration database is not available")

    engine = create_engine(
        database_url,
        connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 2},
    )
    migration = _load_foundation_migration()
    try:
        with engine.begin() as connection:
            context = MigrationContext.configure(connection)
            with Operations.context(context):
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
