"""Derive deployment readiness from the migration graph shipped with this release."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def expected_database_revision() -> str:
    config = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
    # get_current_head deliberately raises on a fork instead of silently picking
    # a branch or treating an old database as compatible with a newer release.
    head = ScriptDirectory.from_config(config).get_current_head()
    if head is None:
        raise RuntimeError("Deployment has no active database migration head")
    return head
