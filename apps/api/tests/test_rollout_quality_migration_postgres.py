"""Real PostgreSQL legacy evidence preservation; only a rollback-owned schema."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def test_quality_migration_archives_legacy_assumptions_and_removes_success_defaults():
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url.host == "127.0.0.1"
    engine = create_engine(url)
    schema = "quality_test_" + uuid4().hex
    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    module = script.get_revision("20261020_0041").module
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                conn.execute(text(f'SET LOCAL search_path TO "{schema}",public'))
                conn.execute(
                    text("""
                    CREATE TABLE agent_rollout_observations (
                      id integer PRIMARY KEY,
                      structured_success boolean NOT NULL DEFAULT true,
                      tool_success boolean NOT NULL DEFAULT true,
                      hard_violation boolean NOT NULL DEFAULT false,
                      unsupported_claim boolean NOT NULL DEFAULT false
                    )
                """)
                )
                conn.execute(
                    text("""
                    INSERT INTO agent_rollout_observations(id) VALUES(1);
                    INSERT INTO agent_rollout_observations
                      (id,tool_success,hard_violation,unsupported_claim)
                      VALUES(2,false,true,true)
                """)
                )
                with Operations.context(MigrationContext.configure(conn)):
                    module.upgrade()
                rows = (
                    conn.execute(
                        text("SELECT * FROM agent_rollout_observations ORDER BY id")
                    )
                    .mappings()
                    .all()
                )
                assert rows[0]["structured_success"] is True
                assert rows[0]["quality_evidence"]["legacy_unmeasured"] == {
                    "tool_success": True,
                    "hard_violation": False,
                    "unsupported_claim": False,
                }
                assert rows[1]["quality_evidence"]["legacy_unmeasured"] == {
                    "tool_success": False,
                    "hard_violation": True,
                    "unsupported_claim": True,
                }
                assert all(rows[0][field] is None for field in module.FIELDS)
                # Retain adverse historical signals conservatively; never hide
                # an already reported violation while removing assumed success.
                assert rows[1]["tool_success"] is False
                assert rows[1]["hard_violation"] is True
                assert rows[1]["unsupported_claim"] is True
                conn.execute(
                    text("INSERT INTO agent_rollout_observations(id) VALUES(3)")
                )
                assert conn.execute(
                    text(
                        "SELECT tool_success,hard_violation,unsupported_claim FROM agent_rollout_observations WHERE id=3"
                    )
                ).one() == (None, None, None)
                with (
                    Operations.context(MigrationContext.configure(conn)),
                    pytest.raises(RuntimeError, match="populated rollout quality"),
                ):
                    module.downgrade()
                assert (
                    conn.scalar(text("SELECT count(*) FROM agent_rollout_observations"))
                    == 3
                )
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
