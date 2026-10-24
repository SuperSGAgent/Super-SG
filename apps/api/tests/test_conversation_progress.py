"""Progress is an owned coarse read, not a partial answer or replay trigger."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session
from test_bounded_workflows import USER_ID, _start, _task, postgres_engine

from api.services.conversation_progress import conversation_progress
from api.services.user_tasks import UserTaskNotFoundError
from api.services.workflows import RentalWorkflowService

__all__ = ["postgres_engine"]


def test_exact_request_owner_stage_and_terminal_reads_do_not_expose_data(postgres_engine):
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        def read(owner=USER_ID, message="msg-1"):
            return conversation_progress(session, user_id=owner, task_id=task.id, client_message_id=message)
        assert read().stage == "starting"
        run = _start(session, task.id)
        service = RentalWorkflowService(session)
        assert read().stage == "understanding"
        with pytest.raises(UserTaskNotFoundError):
            read("foreign")
        assert read(message="different-request").stage == "starting"
        for tool, expected in (("listings.search", "retrieving"), ("commute.compare", "checking_travel"), ("products.search", "retrieving")):
            service.append_event(run, "tool.authorized", {"tool": tool, "parameters": {"secret": "not public"}})
            assert read().model_dump() == {"stage": expected}
        run.tool_calls_used = 1
        service.append_event(run, "agent.phase", {"stage": "model", "step": 2})
        assert read().stage == "validating"
        run.status = "completed"
        assert read().model_dump() == {"stage": "ready"}
        run.status = "failed"
        assert read().stage == "failed"


def test_expired_guest_archived_task_and_expired_run_are_not_active_progress(postgres_engine):
    with Session(postgres_engine) as session, session.begin():
        task = _task(session)
        run = _start(session, task.id)
        def read():
            return conversation_progress(session, user_id=USER_ID, task_id=task.id, client_message_id="msg-1")
        run.deadline_at = datetime.now(UTC) - timedelta(seconds=1)
        assert read().stage == "failed"
        task.is_guest = True
        task.retention_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        with pytest.raises(UserTaskNotFoundError):
            read()
        task.is_guest = False
        task.retention_expires_at = None
        task.status = "archived"
        with pytest.raises(UserTaskNotFoundError):
            read()
