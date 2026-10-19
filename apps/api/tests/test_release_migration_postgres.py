"""Fresh release graph in both supported extension layouts."""

import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from api.services.migration_contract import expected_database_revision

API = Path(__file__).parents[1]


@pytest.mark.parametrize("extension_schema", ["public", "extensions"])
def test_release_migrations_roundtrip(extension_schema):
    url = make_url(os.environ["TEST_DATABASE_URL"])
    # Never upgrade the supplied database; allocate and clean only our own DB.
    assert url.host == "127.0.0.1"
    name = "spec044_release_" + uuid4().hex
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    target = url.set(database=name)
    engine = create_engine(target)
    environment = os.environ | {
        "DATABASE_URL": target.render_as_string(hide_password=False),
        "APP_ENV": "test",
        "FRONTEND_ORIGIN": "http://localhost:3000",
        "OPENAI_API_KEY": "",
    }

    def migrate(action, revision):
        result = subprocess.run(
            [str(API / ".venv/bin/alembic"), action, revision],
            cwd=API,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, (
            f"{action} {revision} failed ({extension_schema})"
        )

    try:
        with engine.begin() as conn:
            if extension_schema != "public":
                conn.execute(text("CREATE SCHEMA extensions"))
            for extension in ("postgis", "pg_trgm"):
                conn.execute(
                    text(f"CREATE EXTENSION {extension} SCHEMA {extension_schema}")
                )
        migrate("upgrade", "head")
        with engine.begin() as conn:
            assert (
                conn.scalar(text("SELECT version_num FROM alembic_version"))
                == expected_database_revision()
            )
            assert conn.scalar(
                text("SELECT to_regclass('public.owner_listing_submissions')")
            )
            conn.execute(text("CREATE TABLE spec044_retained_evidence (value text)"))
            conn.execute(
                text("INSERT INTO spec044_retained_evidence VALUES ('preserved')")
            )
        migrate("downgrade", "20260915_0035")
        with engine.connect() as conn:
            assert (
                conn.scalar(
                    text("SELECT to_regclass('public.owner_listing_submissions')")
                )
                is None
            )
            assert (
                conn.scalar(text("SELECT value FROM spec044_retained_evidence"))
                == "preserved"
            )
        migrate("upgrade", "head")
        with engine.connect() as conn:
            assert (
                conn.scalar(text("SELECT version_num FROM alembic_version"))
                == expected_database_revision()
            )
            assert (
                conn.scalar(text("SELECT value FROM spec044_retained_evidence"))
                == "preserved"
            )
            schemas = (
                conn.execute(
                    text(
                        "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n "
                        "ON e.extnamespace=n.oid WHERE e.extname IN ('postgis','pg_trgm')"
                    )
                )
                .scalars()
                .all()
            )
            assert schemas == [extension_schema, extension_schema]
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
