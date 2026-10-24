"""Standalone trips use domain state, leases and replay without rental state."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker
from test_bounded_workflows import postgres_engine
from test_point_journeys import lookup

from api.domain.capability_conversation import CapabilityMessage
from api.domain.user_tasks import UserTaskCreate
from api.llm.contracts import GenerationUsage
from api.llm.releases import ResolvedAgentRelease
from api.modules.journey import journey_module
from api.persistence.models import (
    CapabilityTaskState,
    CapabilityTurn,
    RentalPreferenceTurn,
    UserTask,
)
from api.security.auth import AuthenticatedPrincipal
from api.services.capability_conversations import (
    CapabilityConflict,
    run_capability_conversation,
)
from api.services.user_tasks import UserTaskService

__all__ = ["postgres_engine"]


@pytest.fixture
def independent(postgres_engine, monkeypatch):
    import api.services.capability_conversations as service
    from api.llm.contracts import ModelEndpoint
    factory = sessionmaker(postgres_engine, expire_on_commit=False)
    owner = str(uuid4())
    principal = AuthenticatedPrincipal(owner, {"role": "authenticated"})
    with factory.begin() as session:
        task = UserTaskService(session).create(owner, UserTaskCreate(task_type="journey", title="test trip"))
    release = ResolvedAgentRelease(id=None, label="test only", protocol_version="1",
        primary=ModelEndpoint("openai_compatible", "https://example.invalid", "gpt-test", "", None),
        fallback=None, behavior={}, policy={"enabled_capabilities": ["journey"], "max_tool_calls_per_turn": 4}, managed=False)
    monkeypatch.setattr(service, "resolve_agent_release_plan", lambda *a, **kw: SimpleNamespace(served=release))
    actions = []

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kw):
            action = actions.pop(0)
            if "outcome" in kw["response_model"].model_fields:
                action = {"outcome": "advice", **action}
            if "segments" in kw["response_model"].model_fields and "reply" in action:
                action = {**action, "segments": [{"kind": "text", "text": action["reply"]}]}
                action.pop("reply")
            if "action" not in kw["response_model"].model_fields:
                action = {k: v for k, v in action.items() if k != "action"}
            return SimpleNamespace(value=kw["response_model"].model_validate(action),
                generation=SimpleNamespace(model="gpt-test", usage=GenerationUsage(total_tokens=10)))

    return SimpleNamespace(factory=factory, owner=owner, principal=principal, task=task.id,
                           actions=actions, runtime=Runtime, module=journey_module())


def post(case, message, *, client=None, revision=0, principal=None, provider=None):
    return run_capability_conversation(session_factory=case.factory, runtime_class=case.runtime,
        principal=principal or case.principal, task_id=case.task,
        request=CapabilityMessage(message=message, client_message_id=client or uuid4().hex, base_revision=revision),
        module=case.module, address_provider=provider or lookup())


def test_standalone_endpoint_state_replay_and_other_owner_isolation(independent, monkeypatch):
    from api.modules import journey as module
    seen = []

    def plan(session, **kw):
        kw["state_fence"](session, kw["user_id"], kw["task_id"], kw["preference_revision"])
        seen.append(kw["journey"])
        return {"status": "needs_resolution", "journey_input": kw["journey"].model_dump(mode="json")}

    monkeypatch.setattr(module, "plan_journey", plan)
    c = independent
    c.actions.extend([{"action": "tools", "calls": [{"tool": "journey.plan", "origin": "阿裕尼地铁站", "destination": "SIM"}]},
                      {"action": "answer", "reply": "保留起终点，地点尚待确认。"}])
    result = post(c, "从阿裕尼地铁站去SIM", client="same")
    assert result["final_answer_valid"] and result["revision"] == 1
    assert seen[0].origin.query == "阿裕尼地铁站"
    replay = post(c, "从阿裕尼地铁站去SIM", client="same")
    assert replay["replayed"] and len(seen) == 1
    with pytest.raises(CapabilityConflict):
        post(c, "不同内容", client="same")
    with pytest.raises(LookupError):
        post(c, "从阿裕尼地铁站去SIM", client="same", principal=AuthenticatedPrincipal("other", {"role": "authenticated"}))
    with c.factory() as session:
        task = session.get(UserTask, c.task)
        assert task.preference_state == {} and task.preference_revision == 0
        assert session.scalar(select(func.count()).select_from(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == c.task)) == 0
        item = UserTaskService(session).get(c.owner, c.task)
        assert item.capability_revision == 1 and len(item.conversation_messages) == 2
        assert item.preference_state == {} and item.preference_constraints == ()


def test_rejected_final_cannot_commit_partial_trip_and_failed_run_is_terminal(independent, monkeypatch):
    c = independent
    monkeypatch.setattr("api.modules.journey.plan_journey", lambda *a, **kw: {"status": "needs_resolution"})
    c.actions.extend([{"action": "tools", "calls": [{"tool": "journey.plan", "origin": "Aljunied MRT", "destination": "SIM"}]},
                      *[{"action": "answer", "reply": "车程大约10分钟"} for _ in range(3)]])
    result = post(c, "Aljunied MRT去SIM")
    assert not result["final_answer_valid"]
    with c.factory() as session:
        assert session.get(CapabilityTaskState, c.task) is None
        assert session.scalar(select(func.count()).select_from(CapabilityTurn).where(CapabilityTurn.task_id == c.task)) == 1
        failed = session.scalar(select(CapabilityTurn).where(CapabilityTurn.task_id == c.task))
        assert failed.response["final_answer_valid"] is False and failed.user_message == "Aljunied MRT去SIM"
        from api.persistence.models import RentalWorkflowRun
        run = session.get(RentalWorkflowRun, __import__('uuid').UUID(result["workflow_run_id"]))
        assert run.status == "failed" and run.lease_owner is None


def test_client_ui_state_cannot_modify_server_trip(independent):
    from api.domain.user_tasks import UserTaskUpdate
    c = independent
    with c.factory.begin() as session:
        task = session.get(UserTask, c.task)
        UserTaskService(session).update(c.owner, c.task, UserTaskUpdate(
            state={"capability_state": {"destination": "forged"}}, expected_revision=task.revision))
        assert session.get(CapabilityTaskState, c.task) is None
        assert UserTaskService(session).get(c.owner, c.task).capability_state == {}


def test_real_trip_service_accepts_independent_task_and_records_provider_without_inventory(independent):
    from test_advisor_routes_postgres import FixtureProvider

    from api.persistence.models import RentalWorkflowToolRun
    c = independent
    provider = FixtureProvider()
    c.actions.extend([{"action": "tools", "calls": [{"tool": "journey.plan", "origin": "570408", "destination": "609930"}]},
                      {"action": "answer", "reply": "地图查询已完成，可继续比较出发时间。"}])
    response = run_capability_conversation(session_factory=c.factory, runtime_class=c.runtime,
        principal=c.principal, task_id=c.task, request=CapabilityMessage(
            message="570408去609930", client_message_id="live-service-fixture", base_revision=0),
        module=c.module, address_provider=lookup(), route_provider=provider)
    assert response["final_answer_valid"] and provider.calls == 1
    with c.factory() as session:
        tool = session.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.task_id == c.task))
        assert tool.result["measured_reference_route"]
        assert tool.result["journey_input"]["origin"]["query"] == "570408"
        assert session.get(UserTask, c.task).preference_state == {}


def test_stale_revision_rejected_before_model_and_provider(independent):
    c = independent
    with pytest.raises(CapabilityConflict, match="REVISION"):
        post(c, "不同版本", revision=1)
    assert c.actions == []
