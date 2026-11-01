"""A repairable model failure stays unavailable until a valid proposal replaces it."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_composition_v2_postgres import runtime_for
from test_task_purpose_v2_binding import proposal

from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun


@pytest.mark.parametrize("recover", [False, True])
def test_malformed_model_exhaustion_is_not_user_missing_goal_and_valid_repair_clears_it(agent, monkeypatch, recover):  # noqa: F811
    runtime_for(agent, monkeypatch)
    for _ in range(1 if recover else 4):
        agent.actions.append(LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE,
            generation=GenerationResult(content="broken output", model="controlled-no-network",
                usage=GenerationUsage(total_tokens=73))))
    message = "先保存条件，预算稍后再补。"
    if recover:
        agent.actions.append({"task_context": proposal("先保存条件", "needs"),
            "reply": "你每月房租的上限是多少？"})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == (2 if recover else 4)
    assert body["conversation_agent"]["tool_calls"] == 0
    assert not body["advisor"]["candidate_ids"]
    if recover:
        assert "上限" in body["reply"] and "暂时没能处理" not in body["reply"]
    else:
        assert "暂时没能处理" in body["reply"] and "请说明" not in body["reply"]
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, body["workflow_run_id"])
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id).order_by(RentalWorkflowEvent.sequence)))
        proof = next(e.payload for e in events if e.event_type == "agent.task_completion")
        assert run.tool_calls_used == 0
        if not recover:
            assert "model_understanding_available" in proof["missing"]
            checkpoint = next(e.payload["state"] for e in reversed(events)
                if e.event_type == "agent.rental_task_checkpoint")
            assert checkpoint["total_tokens"] == 292 and not checkpoint["model_inflight"]
            assert checkpoint["purpose"] is None
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert len(agent.calls) == (2 if recover else 4)
