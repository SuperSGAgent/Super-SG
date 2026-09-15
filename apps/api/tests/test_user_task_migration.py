from pathlib import Path


def test_user_task_migration_is_chained_and_indexed() -> None:
    source = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260910_0012_user_tasks.py"
    ).read_text()
    assert 'down_revision = "20260909_0011"' in source
    assert '"user_tasks"' in source
    assert '"ix_user_tasks_user_activity"' in source
    assert "postgresql.JSONB" in source


def test_guest_history_migration_is_chained_retained_and_audited() -> None:
    source = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260915_0031_guest_auth_history.py"
    ).read_text()
    assert 'down_revision: str | None = "20260915_0030"' in source
    assert '"is_guest"' in source
    assert '"retention_expires_at"' in source
    assert '"guest_account_claims"' in source
    assert '"ck_user_tasks_guest_retention"' in source
