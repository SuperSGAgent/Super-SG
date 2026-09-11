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
