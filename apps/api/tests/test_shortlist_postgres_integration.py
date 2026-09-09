"""Executable Results -> API -> persistence -> Saved reload coverage."""

import importlib.util
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from api.config import settings
from api.main import app
from api.persistence.models import Listing, ListingSource
from api.routes import shortlist as shortlist_route
from api.services.shortlist import ShortlistService

ISSUER = "https://issuer.example.test"
AUDIOENCE = "super-sg-api"
KEY = "test-only-verification-key-with-sufficient-length"


def _load_migrations():
    versions = Path(__file__).parents[1] / "alembic" / "versions"
    modules = []
    for name in (
        "20260822_0001_listing_foundation.py",
        "20260823_0002_listing_normalization.py",
        "20260825_0003_shortlist.py",
        "20260826_0004_shortlist_orphan_rows.py",
        "20260909_0006_admin_publication_workflow.py",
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
    schema = f"spec_011_test_{uuid.uuid4().hex}"
    with admin_engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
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


def _token(user_id: uuid.UUID) -> str:
    return jwt.encode(
        {
            "sub": str(user_id),
            "iss": ISSUER,
            "aud": AUDIOENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "permissions": ["shortlist:write"],
        },
        KEY,
        algorithm="HS256",
    )


def test_results_api_persistence_survives_saved_reload_and_missing_listing(
    postgres_engine: Engine,
) -> None:
    user_id = uuid.uuid4()
    listing_id = uuid.uuid4()
    source_id = uuid.uuid4()
    with Session(postgres_engine) as session, session.begin():
        session.add(
            ListingSource(
                id=source_id,
                source_type="manual",
                name="Executable integration source",
            )
        )
        session.add(
            Listing(
                id=listing_id,
                source_id=source_id,
                listing_type="whole_unit",
                status="active",
            )
        )

    previous = {
        "JWT_TRUSTED_ISSUER": settings.JWT_TRUSTED_ISSUER,
        "JWT_TRUSTED_AUDIENCE": settings.JWT_TRUSTED_AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": settings.JWT_SIGNATURE_ALGORITHM,
        "JWT_VERIFICATION_KEY": settings.JWT_VERIFICATION_KEY,
        "SHORTLIST_PERMISSION": settings.SHORTLIST_PERMISSION,
    }

    def session_override() -> Iterator[Session]:
        with Session(postgres_engine) as session:
            yield session

    settings.JWT_TRUSTED_ISSUER = ISSUER
    settings.JWT_TRUSTED_AUDIENCE = AUDIOENCE
    settings.JWT_SIGNATURE_ALGORITHM = "HS256"
    settings.JWT_VERIFICATION_KEY = KEY
    settings.SHORTLIST_PERMISSION = "shortlist:write"
    original_service = shortlist_route.ShortlistService
    shortlist_route.ShortlistService = ShortlistService
    app.dependency_overrides[shortlist_route.shortlist_session] = session_override
    try:
        headers = {"Authorization": f"Bearer {_token(user_id)}"}
        with TestClient(app) as client:
            added = client.post(
                "/api/v1/shortlist",
                json={"listing_id": str(listing_id)},
                headers=headers,
            )
            assert added.status_code == 200
            assert added.json()["listing_status"] == "active"

            with postgres_engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM listings WHERE id = :listing_id"),
                    {"listing_id": listing_id},
                )

            reloaded = client.get("/api/v1/shortlist", headers=headers)
            assert reloaded.status_code == 200
            assert reloaded.json()["items"] == [
                {
                    "listing_id": str(listing_id),
                    "saved": True,
                    "is_active": None,
                    "saved_at": reloaded.json()["items"][0]["saved_at"],
                    "saved_status": "saved",
                    "listing_status": "missing",
                    "listing": None,
                }
            ]
    finally:
        app.dependency_overrides.clear()
        shortlist_route.ShortlistService = original_service
        for name, value in previous.items():
            setattr(settings, name, value)
