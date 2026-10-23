"""Historical fallback pure contracts and modern atomic failed-turn API acceptance.
Legacy auto-repair API assertions are superseded by typed agent no-commit/replay tests.
"""
from uuid import UUID

import pytest
from rental_chat_test_support import (
    USER_ID,
)
from rental_chat_test_support import (
    postgres_engine as postgres_engine,  # noqa: PLC0414
)
from sqlalchemy.orm import sessionmaker
from test_conversation_agent_postgres import (
    agent as agent,  # noqa: PLC0414
)
from test_conversation_agent_postgres import (
    post,
)

from api.domain.preferences import PreferenceField, PreferenceState, PreferenceValue
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowRun, UserTask
from api.routes import rental_chat
from api.services.rental_fallback import evidence_only_preference_fallback


def test_malformed_model_fallback_extracts_only_grounded_nus_and_price() -> None:
    result = evidence_only_preference_fallback(
        message="你在NUS附近有没有比较便宜的房源。",
        client_message_id="msg-nus",
        state=PreferenceState(),
    )

    operations = {item.field: item for item in result.patch.operations}
    assert set(operations) == {
        PreferenceField.DESTINATION_SCHOOL,
        PreferenceField.PRIORITY,
    }
    assert operations[PreferenceField.DESTINATION_SCHOOL].value == "NUS"
    assert operations[PreferenceField.DESTINATION_SCHOOL].evidence_text == "NUS"
    assert operations[PreferenceField.PRIORITY].value == "price"
    assert operations[PreferenceField.PRIORITY].evidence_text == "比较便宜"
    assert all(item.source_message_id == "msg-nus" for item in operations.values())
    assert result.ready is False
    assert "房源" not in result.reply or "筛选" in result.reply

def test_malformed_model_fallback_preserves_existing_location_without_inventing() -> (
    None
):
    state = PreferenceState(
        revision=4,
        values=(
            PreferenceValue(
                field=PreferenceField.LOCATION_AREA,
                value="Clementi",
                strength="hard",
                source_message_id="old-msg",
                evidence_text="Clementi",
            ),
        ),
    )
    result = evidence_only_preference_fallback(
        message="有没有合租的？",
        client_message_id="msg-shared",
        state=state,
    )

    assert result.patch.base_revision == 4
    assert len(result.patch.operations) == 1
    assert result.patch.operations[0].field == PreferenceField.RENTAL_MODE
    assert result.patch.operations[0].value == "shared"
    assert result.patch.operations[0].evidence_text == "合租"
    assert result.ready is False

def test_malformed_model_fallback_uses_empty_patch_for_unrecognized_text() -> None:
    result = evidence_only_preference_fallback(
        message="你再想想看。",
        client_message_id="msg-unknown",
        state=PreferenceState(revision=2),
    )

    assert result.patch.base_revision == 2
    assert result.patch.operations == ()
    assert result.patch.clarifications == ()
    assert result.ready is False
    assert "原话和已有条件都已保留" in result.reply
    assert "不会当作已满足" in result.reply

def test_malformed_model_fallback_does_not_guess_conflicting_literal_values() -> None:
    result = evidence_only_preference_fallback(
        message="NUS 或 NTU 附近都可以，整租还是合租我还没决定，预算 000。",
        client_message_id="msg-ambiguous",
        state=PreferenceState(),
    )

    assert result.patch.operations == ()
    assert result.ready is False

def test_stale_attempt_cannot_fail_a_new_workflow_lease(postgres_engine, monkeypatch):
    from api.services.workflows import RentalWorkflowService
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    with factory.begin() as session:
        task = UserTask(user_id=USER_ID, task_type="find_home", status="active",
            title="Lease fencing fixture", state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode="json"),
            preference_revision=0, conversation_turn_sequence=0)
        session.add(task)
        session.flush()
        run = RentalWorkflowService(session).start(user_id=USER_ID, task_id=task.id,
            client_message_id="lease-test", request_hash="a" * 64,
            expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=30000, lease_owner="new-owner", lease_seconds=30).run
        run_id = run.id
    rental_chat._fail_workflow(USER_ID, run_id, expected_lease_owner="expired-owner",
        code="WORKFLOW.INTERNAL_ERROR", retryable=True)
    with factory() as session:
        run = session.get(RentalWorkflowRun, run_id)
        assert run.status == "running" and run.lease_owner == "new-owner"
    rental_chat._fail_workflow(USER_ID, run_id, expected_lease_owner="new-owner",
        code="WORKFLOW.INTERNAL_ERROR", retryable=True)
    with factory() as session:
        assert session.get(RentalWorkflowRun, run_id).status == "failed"

@pytest.mark.parametrize("code",[LLMErrorCode.MALFORMED_RESPONSE,LLMErrorCode.TIMEOUT,LLMErrorCode.UPSTREAM_FAILED])
def test_failed_ordinary_model_never_recovers_requirements_by_regex(agent,code):
    agent.actions.extend([LLMRuntimeError(code) for _ in range(3)])
    r=post(agent,"我在NUS上学，预算不超过1500",message_id="no-legacy-repair")
    assert r.status_code==200,r.text
    body=r.json();assert not body["conversation_agent"]["final_answer_valid"]
    assert body["preference_state"]["values"]==[]
    assert code.value in body["conversation_agent"]["errors"]
    with agent.factory() as s:
        run=s.get(RentalWorkflowRun,UUID(body["workflow_run_id"]))
        assert run.status=="failed"
    calls=len(agent.calls);again=post(agent,"我在NUS上学，预算不超过1500",message_id="no-legacy-repair")
    assert again.status_code==200 and again.json()["replayed"] and len(agent.calls)==calls
