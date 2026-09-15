from api.persistence.models import Base, UserTask


def reminders() -> set[str]:
    return {column.name for column in UserTask.__table__.columns}


def test_user_task_table_has_durable_state_and_revision() -> None:
    assert "user_tasks" in Base.metadata.tables
    assert {
        "id",
        "user_id",
        "task_type",
        "status",
        "title",
        "state",
        "revision",
        "last_activity_at",
        "created_at",
        "updated_at",
        "is_guest",
        "retention_expires_at",
    } <= reminders()


def test_user_task_owner_activity_index_exists() -> None:
    indexes = {index.name for index in UserTask.__table__.indexes}
    assert "ix_user_tasks_user_activity" in indexes
    assert "ix_user_tasks_guest_retention" in indexes


def test_user_task_state_is_required() -> None:
    assert UserTask.__table__.c.user_id.nullable is False
    assert UserTask.__table__.c.state.nullable is False
    assert UserTask.__table__.c.revision.nullable is False
