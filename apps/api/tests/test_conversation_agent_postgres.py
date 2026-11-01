"""Actual PostgreSQL orchestration; mocked model/provider are not live evidence."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from rental_chat_test_support import AUDIENCE, ISSUER, KEY, USER_ID, _token
from rental_chat_test_support import (
    postgres_engine as existing_postgres_engine,
)
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from api.config import settings
from api.domain.conversation_agent import AgentStep
from api.domain.preferences import PreferenceState
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.main import app
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    UserTask,
)
from api.routes import rental_chat


@pytest.fixture(scope="module")
def postgres_engine():
    yield from existing_postgres_engine.__wrapped__()


@pytest.fixture
def agent(postgres_engine, monkeypatch):
    factory = sessionmaker(bind=postgres_engine, expire_on_commit=False)
    for name, value in {"JWT_TRUSTED_ISSUER": ISSUER, "JWT_TRUSTED_AUDIENCE": AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": "HS256", "JWT_VERIFICATION_KEY": KEY,
        "LISTING_SEARCH_PERMISSION": "listing:search", "RENTAL_CONVERSATION_AGENT_ENABLED": True,
        "RENTAL_AGENT_MAX_MODEL_CALLS": 4, "WORKFLOW_TIME_BUDGET_MS": 60000}.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    actions = []
    calls = []
    last_answer = []

    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            calls.append(kwargs)
            action = ((last_answer[-1] if last_answer else {"action": "answer", "reply": "按照实际工具结果处理。"})
                      if kwargs.get("schema_name") == "rental_agent_answer_review"
                      else actions.pop(0))
            if isinstance(action, dict) and action.get("action") == "answer":
                last_answer.append(action)
            if isinstance(action, Exception):
                raise action
            return SimpleNamespace(value=AgentStep.model_validate(action),
                generation=GenerationResult(content="{}", model="mock-agent",
                    usage=GenerationUsage(input_tokens=100, output_tokens=50, total_tokens=150)),
                fallback_used=False)

    monkeypatch.setattr(rental_chat, "AgentRuntime", Runtime)
    task_id = uuid4()
    with factory.begin() as session:
        session.add(UserTask(id=task_id, user_id=USER_ID, task_type="find_home", status="active",
            title="SPEC066 synthetic", state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode="json"), preference_revision=0,
            conversation_turn_sequence=0))
    return SimpleNamespace(factory=factory, actions=actions, calls=calls, task=task_id,
                           client=TestClient(app), token=_token())


def post(agent, message, revision=0, message_id=None, token=None):
    return agent.client.post("/api/v1/rental-chat", headers={"Authorization": "Bearer " + (token or agent.token)},
        json={"task_id": str(agent.task), "client_message_id": message_id or str(uuid4()),
              "base_preference_revision": revision, "message": message})


def test_first_transport_timeout_recovers_once_without_tools_and_replay_is_inert(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT),
        {"action": "answer", "reply": "UTown是NUS的大学城，不会更改你的预算。"}])
    mid = str(uuid4())
    first = post(agent, "UTown是什么？只是提问，不改需求，不搜索。", message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert "LLM.TIMEOUT" in body["conversation_agent"]["errors"]
    assert body["conversation_agent"]["model_calls"] == 3  # retry plus required rejection review
    assert body["conversation_agent"]["tool_calls"] == 0
    assert len(agent.calls) == 3
    second = post(agent, "UTown是什么？只是提问，不改需求，不搜索。", message_id=mid)
    assert second.status_code == 200 and second.json()["replayed"]
    assert len(agent.calls) == 3
    with agent.factory() as session:
        owned_run = session.scalar(select(RentalWorkflowRun).where(
            RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.client_message_id == mid))
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.event_type == "agent.first_timeout_recovery",
            RentalWorkflowEvent.run_id == owned_run.id)))
        assert len(events) == 1


def test_repeated_first_transport_failure_stops_without_claiming_completion(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = post(agent, "UTown是什么？只提问，不搜索。")
    assert response.status_code == 200, response.text
    trace = response.json()["conversation_agent"]
    assert not trace["final_answer_valid"]
    assert trace["model_calls"] == 2 and trace["tool_calls"] == 0
    assert len(agent.calls) == 2


def test_question_noop_is_natural_and_replay_does_not_call_model_or_mutate(agent):
    agent.actions.append({"action": "answer", "reply": "NUS是新加坡国立大学。"})
    mid = str(uuid4())
    first = post(agent, "NUS是哪里", message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["reply"] == "NUS是新加坡国立大学。"
    assert body["preference_state"]["values"] == []
    assert body["conversation_agent"]["final_answer_valid"]
    second = post(agent, "NUS是哪里", message_id=mid)
    assert second.status_code == 200 and second.json()["replayed"]
    assert len(agent.calls) == 2
    with agent.factory() as session:
        assert len(list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))) == 1


def repair_only_review(monkeypatch):
    from dataclasses import replace
    original = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        selected = original(*args, **kwargs)
        return replace(selected, served=replace(selected.served,
            policy={**selected.served.policy, "conversation_review_mode": "on_rejection"}))
    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", resolve)


def test_qualified_noop_answer_avoids_duplicate_model_rewrite(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({"action": "answer", "reply": "NUS是新加坡国立大学。"})
    response = post(agent, "NUS是哪里")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert body["conversation_agent"]["review_status"] == "not_required"
    assert body["conversation_agent"]["model_calls"] == 1
    assert not body["preference_state"]["values"]
    assert len(agent.calls) == 1


def test_repair_only_policy_cannot_skip_unsupported_travel_guard(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({"action": "answer", "reply": "The commute takes 30 minutes."})
    response = post(agent, "Where is NUS?")
    assert response.status_code == 200, response.text
    body = response.json()
    assert not body["conversation_agent"]["final_answer_valid"]
    assert body["conversation_agent"]["review_status"] == "failed"
    assert "ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT" in body["conversation_agent"]["errors"]
    assert body["conversation_agent"]["model_calls"] == 3
    assert not body["preference_state"]["values"]


def test_tool_rejection_also_requires_review_without_blocking_independent_answer(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "destination.school", "v": "SIT Punggol", "s": "hard",
             "q": "在SIT的榜鹅校区上学"}]}]},
        {"action": "answer", "reply": "NUS是新加坡国立大学；这轮学校修改尚未保存。"},
    ])
    response = post(agent, "在SIT的榜鹅校区上学，另问NUS是什么学校")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert body["conversation_agent"]["review_status"] == "unchanged"
    assert body["conversation_agent"]["model_calls"] == 3
    assert body["conversation_agent"]["errors"]
    assert not body["preference_state"]["values"]


def test_staged_update_then_answer_commits_once_and_returns_context(agent):
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}],
            "notes": ["希望安静"]}]},
        {"action": "answer", "reply": "会按1500上限找，安静还需要逐套核实。你更倾向整租还是房间？", "intent": "ask"},
    ])
    r = post(agent, "预算最多1500，希望安静")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["preference_revision"] == 1
    assert "1500" in b["reply"] and "几个人入住" in b["reply"]
    assert b["conversation_agent"]["notes"][0]["quote"] == "希望安静"
    assert b["conversation_agent"]["tool_calls"] == 1
    assert len(agent.calls) == 3
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.preference_state["values"][0]["value"] == 1500
        assert task.conversation_turn_sequence == 1


def test_invalid_proposal_is_rejected_not_repaired_or_500(agent):
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "location.area", "v": "West Coast", "s": "hard", "q": "NUS是哪里"}]}]},
        {"action": "answer", "reply": "NUS是新加坡国立大学。没有修改你的找房条件。"},
    ])
    r = post(agent, "NUS是哪里")
    assert r.status_code == 200, r.text
    assert not r.json()["preference_state"]["values"]
    assert "TOOL.INVALID_TYPED_PROPOSAL" in r.json()["conversation_agent"]["errors"]


def test_reset_starts_new_context_epoch_without_deleting_history(agent):
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}],
            "notes": ["希望安静"]}]},
        {"action": "answer", "reply": "预算上限1500，安静仍需核实。"},
    ])
    first = post(agent, "预算最多1500，希望安静")
    assert first.status_code == 200, first.text
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "reset_search": True,
            "reset_quote": "重新开始找房", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 2300, "s": "hard", "q": "预算最多2300"}]}]},
        {"action": "answer", "reply": "新找房需求以2300为上限。"},
    ])
    reset = post(agent, "重新开始找房，预算最多2300", first.json()["preference_revision"])
    assert reset.status_code == 200, reset.text
    assert reset.json()["conversation_agent"]["context_epoch_start_turn"] == 2
    second_plan = agent.calls[-2]
    packet = json.loads(second_plan["messages"][0]["content"])
    assert packet["context_reset_this_turn"]
    assert packet["context"]["preferences"]["values"][0]["value"] == 2300
    from api.services.conversation_context import load_conversation_context
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        turns = list(session.scalars(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence)))
        assert len(turns) == 2
        assert turns[0].user_message == "预算最多1500，希望安静"
        assert context.epoch_start_turn == 2
        assert len(context.recent_dialogue) == 2
        assert context.recent_dialogue[0]["content"] == "重新开始找房，预算最多2300"
        assert all(n.status == "withdrawn" for n in context.notes)
    agent.actions.append({"action": "answer", "reply": "NUS是新加坡国立大学。"})
    question = post(agent, "NUS是哪里", reset.json()["preference_revision"])
    assert question.status_code == 200, question.text
    assert question.json()["conversation_agent"]["context_epoch_start_turn"] == 2
    # Existing API versions each committed turn, including a semantic no-op.
    # Facts/provenance must remain unchanged; do not confuse the turn fence
    # with a semantic requirement edit.
    assert question.json()["preference_state"]["values"] == reset.json()["preference_state"]["values"]
    assert question.json()["preference_revision"] == reset.json()["preference_revision"] + 1


def test_provider_failure_after_staging_saves_validated_updates_with_failed_recommendation(agent):
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}]}]},
        LLMRuntimeError(LLMErrorCode.TIMEOUT, retryable=True),
    ])
    r = post(agent, "预算最多1500")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["preference_state"]["values"][0]["value"] == 1500
    assert "已记下" in b["reply"] and "房源对比" in b["reply"]
    assert not b["conversation_agent"]["final_answer_valid"]
    with agent.factory() as session:
        run = session.get(RentalWorkflowRun, b["workflow_run_id"])
        assert run.status == "failed"
        assert run.lease_owner is None



def seed_personalized_intake(agent):
    """Existing search/failure tests are not incomplete-intake scenarios."""
    from test_rental_constraint_fidelity import preference
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        state = PreferenceState.model_validate(task.preference_state)
        fields = {v.field.value for v in state.values}
        additions = tuple(preference(f, v) for f, v in (
            ("budget.max_monthly_sgd", 1500), ("household.occupants", 1)) if f not in fields)
        task.preference_state = state.model_copy(update={"values": (*state.values, *additions)}).model_dump(mode="json")


def test_actual_search_uses_current_staged_state_not_model_overrides(agent):
    seed_personalized_intake(agent)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}]},
            {"tool": "listings.search"}]},
        {"action": "answer", "reply": "已经按1500上限查询，尚未核实的细节会单独说明。", "citations": ["source-2"]},
    ])
    r = post(agent, "预算最多1500")
    assert r.status_code == 200, r.text
    assert r.json()["conversation_agent"]["tool_calls"] == 2
    assert r.json()["recommendation"]["binding"]["preference_revision"] == r.json()["preference_revision"]
    assert r.json()["recommendation"]["confirmed_matches"] == []
    assert 'maximum_monthly_rent_sgd' in str(agent.calls[-1]["messages"])


def test_invalid_typed_operation_is_an_observation_not_500(agent):
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": "1500", "s": "hard", "q": "预算最多1500"}]}]},
        {"action": "answer", "reply": "这次预算更新没有保存，原条件保持不变。"},
    ])
    r = post(agent, "预算最多1500")
    assert r.status_code == 200, r.text
    assert not r.json()["preference_state"]["values"]
    assert "TOOL.INVALID_TYPED_PROPOSAL" in r.json()["conversation_agent"]["errors"]


def test_place_provider_failure_is_not_no_results_or_requirement_change(agent, monkeypatch):
    from api.enrichment.providers import AddressProviderError
    from api.services import conversation_agent

    class Provider:
        def resolve(self, query):
            raise AddressProviderError("unavailable")
    monkeypatch.setattr(conversation_agent, "address_provider", lambda: Provider())
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "places.lookup", "query": "NUS"}]},
        {"action": "answer", "reply": "NUS是新加坡国立大学；地点服务暂不可用，无法核实详细地址。"},
    ])
    r = post(agent, "NUS是哪里")
    assert r.status_code == 200, r.text
    assert not r.json()["preference_state"]["values"]
    assert r.json()["conversation_agent"]["tool_calls"] == 1
    assert "ENRICHMENT.ADDRESS_PROVIDER_UNAVAILABLE" in r.json()["conversation_agent"]["errors"]


def test_model_call_budget_exhaustion_is_terminal_and_replayable(agent, monkeypatch):
    monkeypatch.setattr(settings, "RENTAL_AGENT_MAX_MODEL_CALLS", 1)
    agent.actions.append({"action": "tools", "calls": [{"tool": "listings.search"}]})
    mid = str(uuid4())
    first = post(agent, "先看看房源", message_id=mid)
    assert first.status_code == 200, first.text
    b = first.json()
    assert not b["conversation_agent"]["final_answer_valid"]
    assert b["conversation_agent"]["tool_calls"] == 0
    assert len(agent.calls) == 1
    again = post(agent, "先看看房源", message_id=mid)
    assert again.status_code == 200 and again.json()["replayed"]
    assert len(agent.calls) == 1


def test_other_owner_is_denied_before_model_execution(agent):
    from datetime import UTC, datetime, timedelta

    import jwt
    token = jwt.encode({"sub": "other-owner", "iss": ISSUER, "aud": AUDIENCE,
        "exp": datetime.now(UTC) + timedelta(minutes=5), "permissions": ["listing:search"]}, KEY,
        algorithm="HS256")
    r = post(agent, "NUS是哪里", token=token)
    assert r.status_code == 404
    assert not agent.calls


def test_concurrent_task_turn_is_fenced_before_second_model_call(agent, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    started, proceed = Event(), Event()
    original = rental_chat.AgentRuntime

    class BlockingRuntime(original):
        def generate_structured(self, **kwargs):
            started.set()
            assert proceed.wait(5)
            return super().generate_structured(**kwargs)

    monkeypatch.setattr(rental_chat, "AgentRuntime", BlockingRuntime)
    agent.actions.append({"action": "answer", "reply": "NUS是新加坡国立大学。"})
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(post, agent, "NUS是哪里")
        assert started.wait(5)
        try:
            other = post(agent, "SMU是哪里")
            assert other.status_code == 409, other.text
        finally:
            proceed.set()
        assert future.result().status_code == 200
    assert len(agent.calls) == 2


def test_expired_lease_cannot_commit_even_a_completed_model_reply(agent, monkeypatch):
    from datetime import UTC, datetime, timedelta
    original = rental_chat.AgentRuntime

    class ExpireLease(original):
        def generate_structured(self, **kwargs):
            result = super().generate_structured(**kwargs)
            with agent.factory.begin() as session:
                run = session.scalar(select(RentalWorkflowRun).where(
                    RentalWorkflowRun.task_id == agent.task, RentalWorkflowRun.status == "running"))
                run.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            return result

    monkeypatch.setattr(rental_chat, "AgentRuntime", ExpireLease)
    agent.actions.append({"action": "answer", "reply": "NUS是新加坡国立大学。"})
    r = post(agent, "NUS是哪里")
    assert r.status_code == 409, r.text
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.preference_revision == 0 and task.conversation_turn_sequence == 0
        assert not task.preference_state["values"]


def test_final_review_failure_preserves_independently_validated_update(agent, monkeypatch):
    original = rental_chat.AgentRuntime

    class FailReview(original):
        def generate_structured(self, **kwargs):
            if kwargs.get("schema_name") == "rental_agent_answer_review":
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
            return super().generate_structured(**kwargs)

    monkeypatch.setattr(rental_chat, "AgentRuntime", FailReview)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算最多1500"}]}]},
        {"action": "answer", "reply": "按1500上限找。"},
    ])
    r = post(agent, "预算最多1500")
    assert r.status_code == 200, r.text
    assert r.json()["preference_state"]["values"][0]["value"] == 1500
    assert "已记下" in r.json()["reply"]
    assert r.json()["conversation_agent"]["review_status"] == "failed"
    assert not r.json()["conversation_agent"]["final_answer_valid"]


def test_native_tools_use_matching_tool_messages_and_atomic_current_clause_evidence(agent, monkeypatch):
    from api.llm.releases import environment_release
    endpoint = environment_release().primary
    monkeypatch.setattr(settings, "RENTAL_AGENT_NATIVE_TOOLS_ENABLED", True)
    monkeypatch.setattr(settings, "RENTAL_AGENT_NATIVE_QUALIFIED_ENDPOINTS",
                        endpoint.base_url.rstrip("/") + "#" + endpoint.model)
    native_calls = [
        ("update_requirements", {"budget_ceiling_sgd": 1500, "utilities_included_required": False,
            "soft_fields": ["utilities_included_required"],
            "evidence_clauses": {"budget_ceiling_sgd": 0, "utilities_included_required": 1}}),
        ("respond", {"reply": "按1500上限找，水电包不包均可。", "intent": "advise"}),
    ]
    original = rental_chat.AgentRuntime
    class NativeRuntime(original):
        def generate_tools(self, **kwargs):
            agent.calls.append(kwargs)
            name, args = native_calls.pop(0)
            message = {"role": "assistant", "content": None, "tool_calls": [{
                "id": "call-0", "type": "function", "function": {"name": name,
                "arguments": json.dumps(args)}}]}
            return SimpleNamespace(generation=GenerationResult(content=json.dumps(message),
                model="mock-native", usage=GenerationUsage(total_tokens=100)), fallback_used=False)
    monkeypatch.setattr(rental_chat, "AgentRuntime", NativeRuntime)
    r = post(agent, "预算最多1500，水电包不包都可以")
    assert r.status_code == 200, r.text
    assert r.json()["conversation_agent"]["final_answer_valid"]
    values = {v["field"]: v for v in r.json()["preference_state"]["values"]}
    assert values["budget.max_monthly_sgd"]["value"] == 1500
    assert values["utilities_included.required"]["value"] is False
    assert values["utilities_included.required"]["evidence_text"] == "水电包不包都可以"
    history = agent.calls[1]["messages"]
    assert [m["tool_call_id"] for m in history if m["role"] == "tool"] == ["call-0"]
    assert len(agent.calls) == 3
    assert agent.calls[0]["tool_choice"] == "required"


def test_read_only_search_snapshot_uses_committed_turn_revision_not_original_revision(agent):
    # Every accepted turn advances the fence even when no preference tool ran.
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'reply': '已查询现有库存，具体适配仍需核实。', 'citations': ['source-1']},
    ])
    response = post(agent, '先看看现有房源')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['preference_state']['values'] == []
    assert body['recommendation']['binding']['preference_revision'] == body['preference_revision'] == 1


def test_failed_batched_update_never_searches_with_missing_new_requirements(agent):
    agent.actions.extend([
        {'action': 'tools', 'calls': [
            {'tool': 'preferences.propose', 'operations': [
                {'f': 'commute.max_minutes', 'v': 15, 's': 'soft', 'q': '想靠近学校'}]},
            {'tool': 'listings.search'}]},
        {'action': 'answer', 'reply': '到学校希望大约多久以内？', 'intent': 'ask'},
    ])
    response = post(agent, '想靠近学校')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['tool_calls'] == 1
    assert 'PREFERENCES.REJECTED_UPDATE_BLOCKS_DEPENDENT_SEARCH' in body['conversation_agent']['errors']
    assert body['preference_state']['values'] == []
    assert body.get('recommendation') is None


def test_phase_diagnostics_are_recorded_once_and_replayed_without_model_calls(agent):
    from api.persistence.models import RentalWorkflowEvent
    agent.actions.append({'action':'answer','reply':'NUS和NTU是两所不同的大学。'})
    mid=str(uuid4());first=post(agent,'NUS和NTU是同一所学校吗',message_id=mid)
    assert first.status_code==200
    run_id=first.json()['workflow_run_id']
    def diagnostics():
        with agent.factory() as session:
            return list(session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id==run_id,RentalWorkflowEvent.event_type=='agent.timings')))
    events=diagnostics();assert len(events)==1
    metrics=events[0].payload
    assert metrics['elapsed_before_final_commit_ms']>=0
    assert {'context_database','model_generate_and_parse','answer_validation'} <= {p['phase'] for p in metrics['phases']}
    assert all(p['duration_ms']>=0 for p in metrics['phases'])
    count=len(agent.calls)
    replay=post(agent,'NUS和NTU是同一所学校吗',message_id=mid)
    assert replay.status_code==200 and replay.json()['replayed']
    assert len(diagnostics())==1 and diagnostics()[0].payload==metrics and len(agent.calls)==count


def test_ordinary_task_uses_one_agent_even_with_retired_switch_disabled(agent, monkeypatch):
    monkeypatch.setattr(settings, "RENTAL_CONVERSATION_AGENT_ENABLED", False)
    agent.actions.append({"action": "answer", "reply": "可以一起比较租金与交通。你主要去哪里工作或上学？"})
    body = post(agent, "我刚到新加坡，想找一个单人间住，哪里租房的价格比较便宜，但还希望出行方便").json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert "租金与交通" in body["reply"]
    assert "未能核实" not in body["reply"]
    assert all(c["schema_name"] != "rental_preference_patch" for c in agent.calls)
    with agent.factory() as session:
        from api.persistence.models import RentalWorkflowToolRun
        assert not list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.tool_name=="places.lookup", RentalWorkflowToolRun.task_id==agent.task)))


def test_extraction_only_rollout_cannot_run_as_unmeasured_conversation(agent,monkeypatch):
    from dataclasses import replace
    original=rental_chat.resolve_agent_release_plan
    def selected(*args,**kwargs):
        return replace(original(*args,**kwargs),rollout_id=uuid4(),mode="shadow")
    monkeypatch.setattr(rental_chat,"resolve_agent_release_plan",selected)
    response=post(agent,"你好")
    assert response.status_code==409
    assert response.json()["detail"]["code"]=="ROLLOUT.CONVERSATION_MIGRATION_REQUIRED"
    assert not agent.calls
    with agent.factory() as s:
        assert s.get(UserTask,agent.task).preference_revision==0
        assert not list(s.scalars(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task)))


def test_reserved_final_composer_can_finish_protocol_failure_without_extra_tools(agent):
    from api.persistence.models import RentalWorkflowEvent
    agent.actions.extend([
        {"action":"tools","calls":[{"tool":"preferences.propose","operations":[{"f":"budget.max_monthly_sgd","v":1500,"s":"hard","q":"预算最多1500"}]}]},
        LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE),LLMRuntimeError(LLMErrorCode.MALFORMED_RESPONSE)])
    response=post(agent,"预算最多1500")
    assert response.status_code==200,response.text
    body=response.json();assert body["conversation_agent"]["final_answer_valid"]
    assert body["conversation_agent"]["model_calls"]==4 and body["conversation_agent"]["tool_calls"]==1
    assert body["preference_state"]["values"][0]["value"]==1500
    with agent.factory() as s:
        events=list(s.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==body["workflow_run_id"],RentalWorkflowEvent.event_type=="agent.final_composition_recovery")))
        assert len(events)==1 and events[0].payload["no_new_tools"]
    packet=json.loads(agent.calls[-1]["messages"][0]["content"])
    assert not {"action","calls","reply"} & set(packet["answer_plan"])


def test_planner_context_carries_current_reply_language_and_fact_authority(agent):
    agent.actions.append({"action":"answer","reply":"可以先比较租金和交通的取舍。"})
    response=post(agent,"我刚到新加坡，想找便宜又方便的单人间")
    assert response.status_code==200,response.text
    packet=json.loads(agent.calls[0]["messages"][0]["content"])
    assert packet["response_language"]=="Chinese"
    assert packet["fact_authority"]["advertisements"]=="reported_not_currently_verified"
    assert "successful_route" in packet["fact_authority"]["numeric_travel"]
    assert packet["context"]["preferences"]["values"]==[]


@pytest.mark.parametrize("direct_compose", [False, True])
@pytest.mark.parametrize("with_optional_details", [False, True])
def test_comparison_pool_precedes_final_selection_and_replay_is_idempotent(agent, monkeypatch, direct_compose, with_optional_details):
    from dataclasses import replace

    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing
    from test_rental_constraint_fidelity import preference

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools

    original_resolver = rental_chat.resolve_agent_release_plan
    def resolver(*a, **kw):
        selected = original_resolver(*a, **kw)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            "conversation_route_tool_enabled": True, "conversation_review_mode": "on_rejection",
            "conversation_prompt_payload_mode": "compact_schema_v1" if direct_compose else "full_schema"}))
    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", resolver)
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = PreferenceState(values=(preference("destination.school", "NUS"), preference("budget.max_monthly_sgd", 1500), preference("household.occupants", 1))).model_dump(mode="json")
    rows = tuple(_listing(eligibility="needs_confirmation", rent=1200+i) for i in range(3))
    selected_ids = (rows[2].listing_id, rows[0].listing_id)
    original_execute = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            self.search_request = ListingSearchRequest(destination_anchors=("NUS",))
            self.search_locality = SimpleNamespace(reference_address="verified fixture reference")
            self.search_result = inventory(*rows)
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(r.listing_id for r in rows)
            return {"status": "succeeded", "listings": [self.card(r) for r in rows]}
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, "execute", execute)
    attempted = []
    def check(*a, **kwargs):
        attempted.append(kwargs["listing_id"])
        return {"status": "needs_origin", "reason": "missing_source_reference",
            "binding": {"task_id": str(agent.task), "listing_id": str(kwargs["listing_id"]),
                "catalog_revision": "fixture-catalog"}}
    monkeypatch.setattr(conversation_commutes, "check_candidate_commute", check)
    agent.actions.extend([
        {"action": "tools", "intent": "preview", "calls": (
            [{"tool": "preferences.propose", "operations": []}, {"tool": "listings.search"},
             {"tool": "listings.detail", "listing_id": str(rows[0].listing_id)},
             {"tool": "listings.detail", "listing_id": str(rows[1].listing_id)}]
            if with_optional_details else [{"tool": "listings.search"}])},
        {"action": "answer", "reply": "两条待核实广告线索，缺少起点，尚无可用通勤。", "intent": "preview", "listing_ids": list(selected_ids)},
    ])
    mid = uuid4().hex
    first = post(agent, "请比较去NUS的这两套线索", message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert body["conversation_agent"]["model_calls"] == 2
    if direct_compose:
        # All checks failed: a measured-pool final author is not warranted.
        # The normal planner draft is replaced by an honest incomplete receipt.
        assert agent.calls[-1]["schema_name"] != "rental_agent_answer_review"
        assert not agent.actions
    expected_pool = [row.listing_id for row in rows]
    assert attempted == expected_pool
    from api.services.conversation_context import load_conversation_context
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert set(context.comparison_history[0].listing_ids) == set(expected_pool)
        assert context.comparison_history[0].catalog_revision == "fixture-catalog"
        if with_optional_details:
            assert body["conversation_agent"]["tool_calls"] == 4
            deferred = list(session.scalars(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == body["workflow_run_id"],
                RentalWorkflowEvent.event_type == "agent.optional_detail_deferred")))
            assert len(deferred) == 1 and deferred[0].payload["tool_executed"] is False
    # An all-address-failure batch still has owned state/catalog work identity,
    # even though no child reached the property binding stage.
    from api.persistence.models import RentalWorkflowToolRun
    with agent.factory.begin() as session:
        tool = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.task_id == agent.task,
            RentalWorkflowToolRun.tool_name == "commute.compare"))
        payload = dict(tool.result)
        payload["catalog_revision"] = "failed-batch-catalog"
        payload["route_observations"] = [dict(c, binding={}) for c in payload["route_observations"]]
        tool.result = payload
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert set(context.comparison_history[0].listing_ids) == set(expected_pool)
        assert context.comparison_history[0].catalog_revision == "failed-batch-catalog"
    assert body["conversation_agent"]["selected_commute_coverage"] == {}
    assert not body["recommendation"]["advisor"]["candidate_ids"]
    assert "还没完成比较" in body["reply"]
    replay = post(agent, "请比较去NUS的这两套线索", message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert attempted == expected_pool
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "preferences.propose", "notes": ["The occupant is female"]}]},
        {"action": "answer", "reply": "The clarification is retained; the saved price and destination stay unchanged.", "intent": "advise"},
    ])
    clarification = post(agent, "The occupant is female", revision=body["preference_revision"])
    assert clarification.status_code == 200
    assert clarification.json()["preference_state"]["values"] == body["preference_state"]["values"]
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert all(h.catalog_revision != "failed-batch-catalog" for h in context.comparison_history)  # A new active comparison may exist; old exclusions must not survive.


def test_nus_introduction_stages_needs_then_asks_without_inventory_or_route_work(agent):
    agent.actions.extend([
        {"action": "tools", "intent": "ask", "calls": [{"tool": "preferences.propose", "operations": [
            {"f": "destination.school", "v": "NUS", "s": "hard", "q": "NUS"},
            {"f": "rental_mode", "v": "shared", "s": "hard", "q": "想找合租"}]}]},
        {"action": "answer", "intent": "ask", "reply": "可以，你每月预算大概多少？"},
    ])
    mid = str(uuid4())
    first = post(agent, "我是 NUS 学生，想找合租", message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert "每月租金预算" in body["reply"] and "NUS" in body["reply"]
    assert not body["advisor"]["candidate_ids"]
    assert {v["field"]: v["value"] for v in body["preference_state"]["values"]} == {
        "destination.school": "NUS", "rental_mode": "shared"}
    assert body["conversation_agent"]["tool_calls"] == 1
    assert body["conversation_agent"]["selected_commute_coverage"] == {}
    packet = json.loads(agent.calls[1]["messages"][0]["content"])
    assert packet["rental_dialogue_policy"]["initial_scope_only"]
    assert not packet["rental_dialogue_policy"]["automatic_comparison_ready"]
    count = len(agent.calls)
    replay = post(agent, "我是 NUS 学生，想找合租", message_id=mid)
    assert replay.json()["replayed"] and len(agent.calls) == count


def test_expired_route_tool_returns_grounded_answer_and_commits_valid_need_once(agent, monkeypatch):
    seed_personalized_intake(agent)
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta

    from api.domain.conversation_agent import CheckCommute
    from api.persistence.models import RentalWorkflowToolRun
    from api.services.conversation_tools import ConversationTools

    resolver = rental_chat.resolve_agent_release_plan
    def route_release(*args, **kwargs):
        selected = resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            "conversation_route_tool_enabled": True}))
    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", route_release)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, CheckCommute):
            # Deterministically simulate network elapsed time, not an8s sleep.
            with agent.factory.begin() as session:
                tool = session.scalar(select(RentalWorkflowToolRun).where(
                    RentalWorkflowToolRun.task_id == agent.task,
                    RentalWorkflowToolRun.tool_name == "commute.check"))
                tool.started_at = datetime.now(UTC) - timedelta(seconds=8)
            return {"status": "succeeded", "late_measurement": "must be discarded"}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, "execute", execute)
    agent.actions.extend([
        {"action": "tools", "calls": [
            {"tool": "preferences.propose", "operations": [
                {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "预算1500"}]},
            {"tool": "commute.check", "listing_id": str(uuid4())}]},
        {"action": "answer", "intent": "ask", "reply": "预算已记下。这次路线查询超时，暂时还没有通勤结果。"},
    ])
    mid = str(uuid4())
    first = post(agent, "预算1500，请查通勤", message_id=mid)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["conversation_agent"]["final_answer_valid"]
    assert body["preference_state"]["values"][0]["value"] == 1500
    with agent.factory() as session:
        tool = session.scalar(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.task_id == agent.task,
            RentalWorkflowToolRun.tool_name == "commute.check"))
        assert tool.status == "failed" and tool.error_code == "TOOL.EXECUTION_TIMEOUT"
        assert "late_measurement" not in tool.result
        run = session.get(RentalWorkflowRun, tool.run_id)
        assert run.status == "completed"
    count = len(agent.calls)
    replay = post(agent, "预算1500，请查通勤", message_id=mid)
    assert replay.status_code == 200 and replay.json()["replayed"]
    assert len(agent.calls) == count


def test_explicit_save_only_receipt_uses_one_model_call_and_no_search(agent,monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({"action":"tools","intent":"update","calls":[
        {"tool":"preferences.propose","save_only_quote":"先不找房","operations":[{"f":"budget.max_monthly_sgd","v":1400,"s":"hard","q":"预算上限1400"}]}]})
    r=post(agent,"预算上限1400，先不找房")
    assert r.status_code==200,r.text
    b=r.json()
    assert b['preference_state']['values'][0]['value']==1400
    assert b['conversation_agent']['model_calls']==1
    assert b['conversation_agent']['tool_calls']==1
    assert b['conversation_agent']['final_answer_valid']
    assert '1400' in b['reply'] and '已记下' in b['reply']


def test_pause_saves_but_does_not_swallow_requested_clarification(agent, monkeypatch):
    from api.persistence.models import RentalWorkflowToolRun
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.extend([
        {'action':'tools', 'calls':[{'tool':'preferences.propose',
            'response_request_quote':'先问我一个关键偏好',
            'operations':[{'f':'budget.max_monthly_sgd','v':1400,'s':'hard','q':'预算上限1400'}]}]},
        {'action':'answer','intent':'ask','reply':'预算已保存；你更看重房间大还是通勤短？'},
    ])
    r = post(agent, '预算上限1400，暂停找房，先问我一个关键偏好')
    assert r.status_code == 200, r.text
    b = r.json()
    assert b['conversation_agent']['final_answer_valid']
    assert b['conversation_agent']['model_calls'] == 2
    assert '？' in b['reply'] and b['preference_state']['values'][0]['value'] == 1400
    with agent.factory() as s:
        assert load_conversation_context(s,user_id=USER_ID,task_id=agent.task).search_paused
        tools=list(s.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id==b['workflow_run_id'])))
        assert [t.tool_name for t in tools] == ['preferences.propose']


def test_failed_original_input_recovers_with_original_provenance_once(agent,monkeypatch):
    from api.domain.date_precision import approximate_move_in
    from api.domain.requirement_semantics import singapore_today
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    original='预计下个月中入住'
    mid=uuid4().hex
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    first=post(agent,original,message_id=mid).json()
    assert not first['conversation_agent']['final_answer_valid'] and not first['preference_state']['values']
    agent.actions.append({'action':'tools','intent':'update','calls':[
        {'tool':'preferences.propose','recover_source_message_id':mid,'recovery_confirmation_quote':'继续',
         'operations':[{'f':'move_in.date_range','v':{'approximate':approximate_move_in(original,today=singapore_today())},'s':'hard','q':original}]}]})
    agent.actions.append({'action':'answer','reply':'已记下11月中旬入住，具体日期未定。'})
    newmid=uuid4().hex
    result=post(agent,'继续',revision=first['preference_revision'],message_id=newmid)
    assert result.status_code==200,result.text
    b=result.json();value=b['preference_state']['values'][0]
    assert value['field']=='move_in.date_range' and value['source_message_id']==mid and value['evidence_text']==original
    assert value['value']['earliest'] is None and value['value']['latest'] is None
    assert '中旬' in b['reply'] and b['conversation_agent']['model_calls']==2
    from api.services.rental_search import search_request_for_preferences
    assert not search_request_for_preferences(PreferenceState.model_validate(b['preference_state'])).criteria
    with agent.factory() as s:
        assert load_conversation_context(s,user_id=USER_ID,task_id=agent.task).pending_input is None
    count=len(agent.calls)
    replay=post(agent,'继续',revision=first['preference_revision'],message_id=newmid)
    assert replay.status_code==200 and replay.json()['replayed'] and len(agent.calls)==count


def test_new_accepted_requirement_invalidates_uncommitted_old_input(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    first=post(agent,'预计下个月中入住').json()
    agent.actions.append({'action':'tools','intent':'update','calls':[{'tool':'preferences.propose',
        'save_only_quote':'先不找房','operations':[{'f':'budget.max_monthly_sgd','v':1300,'s':'hard','q':'最多1300'}]}]})
    changed=post(agent,'最多1300，先不找房',revision=first['preference_revision'])
    assert changed.status_code==200
    with agent.factory() as s:
        assert load_conversation_context(s,user_id=USER_ID,task_id=agent.task).pending_input is None


def test_repeated_timeout_during_continue_keeps_original_pending_input(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    mid=uuid4().hex
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    first=post(agent,"预计下个月中入住",message_id=mid).json()
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    again=post(agent,"继续",revision=first["preference_revision"]).json()
    assert not again["conversation_agent"]["final_answer_valid"]
    with agent.factory() as s:
        pending=load_conversation_context(s,user_id=USER_ID,task_id=agent.task).pending_input
        assert pending.source_message_id==mid and pending.message=="预计下个月中入住"


def test_mid_month_update_survives_later_model_timeout_without_false_success(agent,monkeypatch):
    from api.domain.date_precision import approximate_move_in
    from api.domain.requirement_semantics import singapore_today
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    original="预计下个月中入住，继续帮我找房"
    mid=uuid4().hex
    agent.actions.extend([{"action":"tools","intent":"advise","calls":[
        {"tool":"preferences.propose","operations":[{"f":"move_in.date_range",
         "v":{"approximate":approximate_move_in(original,today=singapore_today())},"s":"hard","q":original}]}]},
         LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response=post(agent,original,message_id=mid).json()
    assert not response["conversation_agent"]["final_answer_valid"]
    value=response["preference_state"]["values"][0]
    assert value["field"]=="move_in.date_range" and value["source_message_id"]==mid
    assert value["value"]["approximate"]["part"]=="middle"
    assert not value["value"]["earliest"] and not value["value"]["latest"]
    assert "已记下" in response["reply"] and "未能完成" in response["reply"]
    with agent.factory() as session:
        assert load_conversation_context(session,user_id=USER_ID,task_id=agent.task).pending_input is None
    count=len(agent.calls)
    replay=post(agent,original,message_id=mid).json()
    assert replay["replayed"] and replay["reply"]==response["reply"] and len(agent.calls)==count


def test_reset_discards_failed_pending_original_without_erasing_history(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    before=post(agent,"预计下个月中入住").json()
    agent.actions.extend([{"action":"tools","calls":[{"tool":"preferences.propose",
        "reset_search":True,"reset_quote":"重新开始"}]},
        {"action":"answer","reply":"已重新开始，想找什么样的住处？"}])
    response=post(agent,"重新开始",revision=before["preference_revision"])
    assert response.status_code==200,response.text
    with agent.factory() as session:
        context=load_conversation_context(session,user_id=USER_ID,task_id=agent.task)
        assert context.pending_input is None
        assert len(list(session.scalars(select(RentalPreferenceTurn.id).where(RentalPreferenceTurn.task_id==agent.task))))==2


def test_empty_recovery_is_not_consumed_or_falsely_reported_saved(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    mid=uuid4().hex
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    first=post(agent,"预计下个月中入住",message_id=mid).json()
    agent.actions.extend([{"action":"tools","calls":[{"tool":"preferences.propose",
        "recover_source_message_id":mid,"recovery_confirmation_quote":"继续"}]},
        {"action":"answer","reply":"入住调整尚未保存。"},
        {"action":"answer","reply":"入住调整尚未保存。"}])
    result=post(agent,"继续",revision=first["preference_revision"]).json()
    assert not result["preference_state"]["values"]
    assert "TOOL.INVALID_TYPED_PROPOSAL" in result["conversation_agent"]["errors"]
    with agent.factory() as session:
        context=load_conversation_context(session,user_id=USER_ID,task_id=agent.task)
        assert context.pending_input.source_message_id==mid
        rejected=list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.event_type=="agent.tool_rejected",
            RentalWorkflowEvent.run_id.in_(select(RentalWorkflowRun.id).where(RentalWorkflowRun.task_id==agent.task)))))
        assert any("RECOVERY.EMPTY_REQUIREMENT_DELTA" in str(e.payload.get("issues")) for e in rejected)
        events=list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.event_type=="input.recovered",
            RentalWorkflowEvent.run_id.in_(select(RentalWorkflowRun.id).where(RentalWorkflowRun.task_id==agent.task)))))
        assert not events


def test_cancel_unsaved_date_invalidates_pending_even_when_values_stay_empty(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    first=post(agent,"预计下个月中入住").json()
    agent.actions.append({"action":"tools","intent":"update","calls":[{"tool":"preferences.propose",
        "save_only_quote":"先不找房","operations":[{"o":"remove","f":"move_in.date_range","q":"先取消入住日期要求"}]}]})
    result=post(agent,"先取消入住日期要求，先不找房",revision=first["preference_revision"])
    assert result.status_code==200,result.text
    assert not result.json()["preference_state"]["values"]
    with agent.factory() as session:
        assert load_conversation_context(session,user_id=USER_ID,task_id=agent.task).pending_input is None


def test_clarification_answer_continues_existing_search_not_receipt(agent,monkeypatch):
    seed_personalized_intake(agent)
    from api.domain.conversation_agent import SearchHomes
    from api.services.conversation_tools import ConversationTools
    repair_only_review(monkeypatch)
    observed=[]
    original=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):observed.append({v.field.value:v.value for v in self.state.values})
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.extend([
        {'action':'tools','intent':'ask','calls':[{'tool':'preferences.propose','operations':[
            {'f':'budget.max_monthly_sgd','v':1500,'s':'hard','q':'预算1500'},
            {'f':'destination.school','v':'NTU','s':'hard','q':'NTU'}]}]},
        {'action':'answer','intent':'ask','reply':'你需要在家做饭吗？'}])
    first=post(agent,'在NTU读书，预算1500，想租房间').json()
    agent.actions.extend([
        {'action':'tools','intent':'update','calls':[{'tool':'preferences.propose','operations':[
            {'f':'cooking.required','v':False,'s':'hard','q':'也可以接受不做饭'}]}]},
        {'action':'answer','intent':'advise','reply':'已用新的做饭条件重新检查候选，报价和到校路程仍需核对。'}])
    mid=uuid4().hex
    result=post(agent,'偶尔小煮，也可以接受不做饭',revision=first['preference_revision'],message_id=mid)
    assert result.status_code==200,result.text
    b=result.json();assert b['conversation_agent']['final_answer_valid']
    assert observed and observed[-1]['cooking.required'] is False
    assert b['conversation_agent']['model_calls'] >= 1
    assert not b['advisor']['candidate_ids']  # Source gaps are not suitable homes.
    with agent.factory() as session:
        runs=select(RentalWorkflowRun.id).where(RentalWorkflowRun.task_id==agent.task,RentalWorkflowRun.client_message_id==mid)
        events=list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id.in_(runs))))
        assert any(e.event_type=='agent.followthrough_search' for e in events)
        assert not any(e.event_type=='agent.requirements_receipt' for e in events)
    count=len(agent.calls)
    replay=post(agent,'偶尔小煮，也可以接受不做饭',revision=first['preference_revision'],message_id=mid)
    assert replay.json()['replayed'] and len(agent.calls)==count


def test_pause_survives_update_and_factual_question_then_explicit_search_resumes(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.append({'action':'tools','intent':'update','calls':[{'tool':'preferences.propose',
        'save_only_quote':'先不要继续找房','operations':[{'f':'budget.max_monthly_sgd','v':1400,'s':'hard','q':'最多1400'}]}]})
    first=post(agent,'最多1400，先不要继续找房').json()
    agent.actions.append({'action':'tools','intent':'update','calls':[{'tool':'preferences.propose',
        'operations':[{'f':'cooking.required','v':False,'s':'hard','q':'不用做饭'}]}]})
    updated=post(agent,'不用做饭',revision=first['preference_revision']).json()
    assert updated['conversation_agent']['model_calls']==1 and updated['conversation_agent']['tool_calls']==1
    agent.actions.append({'action':'answer','reply':'NUS是新加坡国立大学。'})
    factual=post(agent,'NUS是什么大学？',revision=updated['preference_revision']).json()
    assert factual['preference_state']['values']==updated['preference_state']['values']
    with agent.factory() as s:assert load_conversation_context(s,user_id=USER_ID,task_id=agent.task).search_paused
    agent.actions.extend([{'action':'tools','intent':'preview','calls':[{'tool':'listings.search'}]},
        {'action':'answer','reply':'已按现有条件查看库存，未知报价和空房仍需核实。'}])
    resumed=post(agent,'现在开始帮我找房',revision=factual['preference_revision']).json()
    assert resumed['conversation_agent']['final_answer_valid']
    with agent.factory() as s:assert not load_conversation_context(s,user_id=USER_ID,task_id=agent.task).search_paused


def test_typed_resume_performs_search_without_editing_accepted_needs(agent, monkeypatch):
    seed_personalized_intake(agent)
    from api.persistence.models import RentalWorkflowToolRun
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose',
        'save_only_quote': '先暂停找房', 'operations': [
            {'f': 'budget.max_monthly_sgd', 'v': 1500, 's': 'hard', 'q': '预算1500'},
            {'f': 'destination.school', 'v': 'SMU', 's': 'hard', 'q': 'SMU'}]}]})
    first = post(agent, '先暂停找房，预算1500，SMU上课').json()
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'preferences.propose',
            'resume_search_quote': '接着挑选房间'}]},
        {'action': 'answer', 'reply': '已按保存的条件查看库存，报价和通勤还需逐套核对。'}])
    mid = uuid4().hex
    result = post(agent, '接着挑选房间', revision=first['preference_revision'], message_id=mid)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['preference_state']['values'] == first['preference_state']['values']
    with agent.factory() as s:
        assert not load_conversation_context(s, user_id=USER_ID, task_id=agent.task).search_paused
        runs = select(RentalWorkflowRun.id).where(RentalWorkflowRun.task_id == agent.task,
            RentalWorkflowRun.client_message_id == mid)
        assert s.scalar(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id.in_(runs),
            RentalWorkflowToolRun.tool_name == 'listings.search')) is not None
        assert any(e.payload.get('quote') == '接着挑选房间' for e in s.scalars(
            select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id.in_(runs),
                RentalWorkflowEvent.event_type == 'agent.execution_control')))
    count = len(agent.calls)
    assert post(agent, '接着挑选房间', revision=first['preference_revision'], message_id=mid).json()['replayed']
    assert len(agent.calls) == count


def test_paused_old_source_consultation_reads_only_owned_detail_and_stays_paused(agent, monkeypatch):
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing

    from api.domain.conversation_agent import ReadHome, SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services.conversation_context import load_conversation_context
    from api.services.conversation_tools import ConversationTools
    repair_only_review(monkeypatch)
    row = _listing(eligibility='needs_confirmation', rent=1200)
    original = ConversationTools.execute
    executed = []

    def execute(self, call, **kwargs):
        if isinstance(call, (SearchHomes, ReadHome)):
            executed.append(call.tool)
            if isinstance(call, ReadHome):
                assert call.listing_id in self.historical_listing_ids
            self.search_request = ListingSearchRequest()
            self.search_result = inventory(row)
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.add(row.listing_id)
            card = self.decision_card(row, detail=True)
            return {'status': 'succeeded', **({'listing': card} if isinstance(call, ReadHome)
                else {'listings': [card]})}
        return original(self, call, **kwargs)

    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'reply': '这条广告先作待核实线索。',
            'listing_ids': [str(row.listing_id)], 'citations': ['source-1']}])
    first = post(agent, '先看一条广告线索，不限制预算').json()
    agent.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose',
        'save_only_quote': '先暂停找房', 'operations': [
            {'f': 'budget.max_monthly_sgd', 'v': 1500, 's': 'hard', 'q': '预算1500'}]}]})
    paused = post(agent, '先暂停找房，预算1500', revision=first['preference_revision']).json()
    executed.clear()
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'listings.detail', 'listing_id': str(row.listing_id)}]},
        {'action': 'answer', 'reply': '已核对原文，适用人数和月租口径还需确认。',
            'citations': ['source-1']}])
    message = '只核对刚才广告原文，不要新搜索'
    mid = uuid4().hex
    result = post(agent, message, revision=paused['preference_revision'], message_id=mid)
    assert result.status_code == 200, result.text
    body = result.json()
    assert body['conversation_agent']['final_answer_valid']
    assert executed == ['listings.detail']
    assert body['preference_state']['values'] == paused['preference_state']['values']
    with agent.factory() as s:
        assert load_conversation_context(s, user_id=USER_ID, task_id=agent.task).search_paused
    count = len(agent.calls)
    assert post(agent, message, revision=paused['preference_revision'], message_id=mid).json()['replayed']
    assert len(agent.calls) == count and executed == ['listings.detail']


def test_reset_clears_search_pause_without_erasing_history(agent,monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.append({'action':'tools','intent':'update','calls':[{'tool':'preferences.propose',
        'save_only_quote':'先不找房','operations':[{'f':'budget.max_monthly_sgd','v':1400,'s':'hard','q':'最多1400'}]}]})
    first=post(agent,'最多1400，先不找房').json()
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose',
        'reset_search':True,'reset_quote':'重新开始'}]},
        {'action':'answer','reply':'已重新开始，想找什么样的住处？'}])
    reset=post(agent,'重新开始',revision=first['preference_revision'])
    assert reset.status_code==200,reset.text
    with agent.factory() as s:
        assert not load_conversation_context(s,user_id=USER_ID,task_id=agent.task).search_paused
        assert len(list(s.scalars(select(RentalPreferenceTurn.id).where(RentalPreferenceTurn.task_id==agent.task))))==2


def test_source_gap_stops_before_optional_timeout_and_preserves_answered_need(agent,monkeypatch):
    seed_personalized_intake(agent)
    repair_only_review(monkeypatch)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'budget.max_monthly_sgd','v':1500,'s':'hard','q':'预算1500'},
        {'f':'destination.school','v':'NTU','s':'hard','q':'NTU'}]}]},
        {'action':'answer','reply':'需要在家做饭吗？'}])
    first=post(agent,'NTU读书，预算1500').json()
    agent.actions.extend([{'action':'tools','intent':'update','calls':[{'tool':'preferences.propose','operations':[
        {'f':'cooking.required','v':False,'s':'hard','q':'不需要做饭'}]}]},LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    result=post(agent,'不需要做饭',revision=first['preference_revision']).json()
    assert result['conversation_agent']['final_answer_valid']
    assert any(v['field']=='cooking.required' and v['value'] is False for v in result['preference_state']['values'])
    assert not result['advisor']['candidate_ids']
    assert result['conversation_agent']['model_calls'] == 1
    assert "LLM.TIMEOUT" not in result['conversation_agent']['errors']
    assert any(isinstance(item, LLMRuntimeError) for item in agent.actions)  # Fault was never executed.


def test_explicit_pause_does_not_depend_on_model_intent_or_execute_proposed_search(agent,monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({'action':'tools','intent':'advise','calls':[
        {'tool':'preferences.propose','save_only_quote':'先不要继续找房','operations':[
            {'f':'budget.max_monthly_sgd','v':1380,'s':'hard','q':'预算1380'}]},
        {'tool':'listings.search'}]})
    response=post(agent,'先不要继续找房，预算1380').json()
    assert response['conversation_agent']['final_answer_valid']
    assert response['conversation_agent']['model_calls']==1
    assert '暂停' in response['reply']
    with agent.factory() as s:
        from api.persistence.models import RentalWorkflowToolRun
        assert not list(s.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.task_id==agent.task,RentalWorkflowToolRun.tool_name=='listings.search')))


def test_pause_without_model_control_quote_blocks_proposed_and_automatic_search(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({'action': 'tools', 'intent': 'advise', 'calls': [
        {'tool': 'preferences.propose', 'operations': [
            {'f': 'budget.max_monthly_sgd', 'v': 1450, 's': 'hard', 'q': '预算1450'}]},
        {'tool': 'listings.search'}]})
    response = post(agent, '先暂停找房，预算1450，别重新搜索')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['conversation_agent']['model_calls'] == 1
    assert body['preference_state']['values'][0]['value'] == 1450
    with agent.factory() as s:
        from api.persistence.models import RentalWorkflowToolRun
        assert not list(s.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.task_id == agent.task,
            RentalWorkflowToolRun.tool_name.in_(['listings.search', 'commute.compare']))))


def test_expired_detail_is_failed_observation_and_does_not_authorize_siblings(agent, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from api.domain.conversation_agent import ReadHome
    from api.persistence.models import RentalWorkflowToolRun
    from api.services.conversation_tools import ConversationTools
    repair_only_review(monkeypatch)
    original = ConversationTools.execute
    seen = []
    def execute(self, call, **kwargs):
        if isinstance(call, ReadHome):
            seen.append(call.listing_id)
            with agent.factory.begin() as s:
                tool = s.scalar(select(RentalWorkflowToolRun).where(
                    RentalWorkflowToolRun.task_id == agent.task,
                    RentalWorkflowToolRun.status == 'running'))
                tool.started_at = datetime.now(UTC) - timedelta(seconds=6)
            return {'status': 'succeeded', 'listing': {'listing_id': str(call.listing_id),
                'late_price': 900}}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    agent.actions.extend([{'action': 'tools', 'calls': [
        {'tool': 'listings.detail', 'listing_id': str(uuid4())},
        {'tool': 'listings.detail', 'listing_id': str(uuid4())}]},
        {'action': 'answer', 'reply': '这次详情读取超时，暂时不能确认双人报价。'}])
    result = post(agent, '请核对刚才房源的双人报价')
    assert result.status_code == 200, result.text
    assert result.json()['conversation_agent']['final_answer_valid']
    assert len(seen) == 1
    with agent.factory() as s:
        tools = list(s.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.task_id == agent.task)))
        assert len(tools) == 1 and tools[0].status == 'failed'
        assert tools[0].completed_at is not None and 'listing' not in tools[0].result
        assert s.get(RentalWorkflowRun, tools[0].run_id).status == 'completed'


def test_final_author_timeout_retries_only_composition_inside_original_budget(agent,monkeypatch):
    repair_only_review(monkeypatch)
    original=rental_chat.AgentRuntime
    class TransientReview(original):
        attempts=0
        def generate_structured(self,**kwargs):
            if kwargs.get('schema_name')=='rental_agent_answer_review':
                type(self).attempts+=1
                if self.attempts==1:
                    agent.calls.append(kwargs)
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return SimpleNamespace(value=AgentStep(action='answer',reply='预算已保存；未核实的路线不会当作匹配。'),
                    generation=GenerationResult(content='{}',model='mock-agent',usage=GenerationUsage(input_tokens=100,output_tokens=20,total_tokens=120)),fallback_used=False)
            return super().generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat,'AgentRuntime',TransientReview)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'preferences.propose','operations':[
        {'f':'budget.max_monthly_sgd','v':1400,'s':'hard','q':'预算1400'}]}]},
        {'action':'answer','reply':'到学校约17分钟。'}])
    result=post(agent,'预算1400').json()
    assert result['conversation_agent']['final_answer_valid']
    assert result['conversation_agent']['model_calls']==4
    assert result['conversation_agent']['tool_calls']==1
    assert 'LLM.TIMEOUT' in result['conversation_agent']['errors']
    assert TransientReview.attempts==2
    with agent.factory() as s:
        events=list(s.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id.in_(select(RentalWorkflowRun.id).where(RentalWorkflowRun.task_id==agent.task)),
            RentalWorkflowEvent.event_type=='agent.final_author_retry')))
        assert len(events)==1 and events[0].payload['no_new_tools']


def test_timed_out_author_preserves_measured_pool_without_extra_calls(agent,monkeypatch):
    from dataclasses import replace

    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing
    from test_rental_constraint_fidelity import preference

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools
    from api.services.search import _projection_metadata
    original_resolver=rental_chat.resolve_agent_release_plan
    def resolver(*a,**kw):
        selected=original_resolver(*a,**kw)
        return replace(selected,served=replace(selected.served,policy={**selected.served.policy,
            'conversation_route_tool_enabled':True,'conversation_review_mode':'on_rejection',
            'conversation_prompt_payload_mode':'compact_schema_v1'}))
    monkeypatch.setattr(rental_chat,'resolve_agent_release_plan',resolver)
    with agent.factory.begin() as s:
        s.get(UserTask,agent.task).preference_state=PreferenceState(values=(preference('destination.school','NUS'), preference('budget.max_monthly_sgd',1500), preference('household.occupants',1))).model_dump(mode='json')
    rows=tuple(_listing(eligibility='needs_confirmation',rent=1200+i) for i in range(2))
    original_execute=ConversationTools.execute
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            self.search_request=ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality=SimpleNamespace(reference_address='verified fixture reference')
            self.search_result=inventory(*rows).model_copy(update={'projection':_projection_metadata(kwargs['session'])})
            self.search_identity=state_identity(self.state)
            self.observed_listing_ids.update(r.listing_id for r in rows)
            return {'status':'succeeded','listings':[self.card(r) for r in rows]}
        return original_execute(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    def check(*a,**kw):
        row=next(r for r in rows if r.listing_id==kw['listing_id'])
        return {'status':'succeeded','measured_reference_route':True,'measurement_scope':'reference_endpoints_not_property_doorstep',
            'binding':{'task_id':str(agent.task),'listing_id':str(row.listing_id),'observation_id':str(row.observation_id),
                       'catalog_revision':kw['catalog_fence'],'preference_revision':0},
            'origin_reference':{'label':'Station A'},'destination_reference':{'label':'NUS'},
            'route':{'mode':'transit','travel_at':'2026-10-26T08:30:00+08:00','expires_at':'2099-01-01T00:00:00+00:00',
                     'itineraries':[{'total_seconds':840,'walking_seconds':120,'transfers':0,'legs':[]}]}}
    monkeypatch.setattr(conversation_commutes,'check_candidate_commute',check)
    original_runtime=rental_chat.AgentRuntime
    class FinalTimeout(original_runtime):
        def generate_structured(self,**kwargs):
            if kwargs.get('schema_name')=='rental_agent_answer_review':
                agent.calls.append(kwargs)
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
            return super().generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat,'AgentRuntime',FinalTimeout)
    agent.actions.append({'action':'tools','intent':'preview','calls':[{'tool':'listings.search'}]})
    mid=uuid4().hex
    response=post(agent,'请比较去NUS的房间',message_id=mid)
    assert response.status_code==200,response.text
    body=response.json();trace=body['conversation_agent']
    assert trace['final_answer_valid'] and trace['review_status']=='failed'
    assert trace['model_calls']==3 and trace['tool_calls']==2 and 'LLM.TIMEOUT' in trace['errors']
    assert body['fallback_used'] and body['advisor']['model_status']=='fallback'
    assert body['reply'].count('大概14分钟')==2 and '完整比较尚未完成' in body['reply']
    before_calls=len(agent.calls)
    assert post(agent,'请比较去NUS的房间',message_id=mid).json()['replayed'] and len(agent.calls)==before_calls
    with agent.factory() as s:
        run=s.scalar(select(RentalWorkflowRun).where(RentalWorkflowRun.task_id==agent.task,RentalWorkflowRun.client_message_id==mid))
        events=list(s.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id==run.id,RentalWorkflowEvent.event_type=='agent.source_preview')))
        assert len(events)==1 and events[0].payload['no_new_calls'] and events[0].payload['model_composition_failed']


def test_budget_without_party_defers_inventory_and_preserves_validated_budget(agent, monkeypatch):
    from api.persistence.models import RentalWorkflowToolRun
    repair_only_review(monkeypatch)
    agent.actions.append({'action':'tools','calls':[
        {'tool':'preferences.propose','operations':[
            {'f':'budget.max_monthly_sgd','v':1200,'s':'hard','q':'预算1200'}]},
        {'tool':'listings.search'}]})
    mid=uuid4().hex
    result=post(agent,'预算1200，有合适房源吗',message_id=mid).json()
    assert result['conversation_agent']['final_answer_valid']
    assert result['conversation_agent']['model_calls']==1
    assert result['preference_state']['values'][0]['value']==1200
    assert '几个人' in result['reply'] and result['recommendation'] is None
    with agent.factory() as s:
        tool_names=list(s.scalars(select(RentalWorkflowToolRun.tool_name).where(
            RentalWorkflowToolRun.task_id==agent.task)))
        assert tool_names==['preferences.propose']
    count=len(agent.calls)
    replay=post(agent,'预算1200，有合适房源吗',message_id=mid).json()
    assert replay['replayed'] and replay['reply']==result['reply'] and len(agent.calls)==count


def test_explicit_browse_can_query_ads_without_saving_an_invented_budget_or_party(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.extend([{'action':'tools','calls':[{'tool':'listings.search'}]},
        {'action':'answer','reply':'先浏览现有广告，尚未按你的个人条件匹配。','intent':'advise'}])
    result=post(agent,'先看看广告，预算和人数以后再确定').json()
    assert result['conversation_agent']['final_answer_valid']
    assert result['conversation_agent']['tool_calls']==1
    assert not result['preference_state']['values']
    assert result['recommendation'] is not None


def test_direct_commute_request_cannot_bypass_missing_personalized_intake(agent, monkeypatch):
    repair_only_review(monkeypatch)
    agent.actions.append({'action':'tools','calls':[
        {'tool':'preferences.propose','operations':[
            {'f':'budget.max_monthly_sgd','v':1200,'s':'hard','q':'预算1200'}]},
        {'tool':'commute.compare','listing_ids':[str(uuid4())]}]})
    result=post(agent,'预算1200，帮我比较合适房源').json()
    assert result['conversation_agent']['final_answer_valid']
    assert result['conversation_agent']['tool_calls']==1 and '几个人' in result['reply']
    assert result['recommendation'] is None


def test_unresolved_school_preview_is_replaced_by_blocked_receipt_not_ads(agent, monkeypatch):
    from test_advisor_ranking import inventory
    from test_progressive_recommendations import _listing
    from test_rental_constraint_fidelity import preference

    from api.domain.conversation_agent import LookupPlace, SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services.conversation_tools import ConversationTools
    repair_only_review(monkeypatch)
    seed_personalized_intake(agent)
    with agent.factory.begin() as s:
        task=s.get(UserTask,agent.task)
        current=PreferenceState.model_validate(task.preference_state)
        task.preference_state=current.model_copy(update={'values':(*current.values,preference('destination.school','NUS医学院'))}).model_dump(mode='json')
    row=_listing(eligibility='needs_confirmation',rent=1000)
    original=ConversationTools.execute
    looked=[]
    def execute(self,call,**kwargs):
        if isinstance(call,SearchHomes):
            self.search_request=ListingSearchRequest(destination_anchors=('NUS医学院',))
            self.search_result=inventory(row);self.search_identity=state_identity(self.state)
            self.search_locality=SimpleNamespace(reference_address=None)
            self.observed_listing_ids.add(row.listing_id)
            return {'status':'succeeded','destination_resolution':{'status':'not_resolved'},'listings':[self.card(row)]}
        if isinstance(call,LookupPlace):
            looked.append(call.query)
            return {'status':'succeeded','resolution_status':'unresolved','attempted_queries':[call.query]}
        return original(self,call,**kwargs)
    monkeypatch.setattr(ConversationTools,'execute',execute)
    agent.actions.extend([{'action':'tools','intent':'preview','calls':[{'tool':'listings.search'}]},
        {'action':'answer','intent':'preview','reply':'这里有一套初步线索。','listing_ids':[str(row.listing_id)]}])
    result=post(agent,'帮我找去学校方便的房源').json()
    assert result['conversation_agent']['final_answer_valid']
    assert looked==['NUS医学院']
    assert not result['recommendation']['advisor']['candidate_ids']
    assert result['recommendation']['advisor']['reason_codes']==['RENTAL.DESTINATION_UNRESOLVED']
    assert '不需要具体楼栋' in result['reply'] and '不代表没有房源' in result['reply']
    assert result['conversation_agent']['selected_commute_coverage']=={}


def test_exact_pause_persists_across_clarification_and_next_turn(agent, monkeypatch):
    from api.services.conversation_context import load_conversation_context
    repair_only_review(monkeypatch)
    agent.actions.append({'action': 'answer', 'reply': '请说明要比较哪两条已展示广告。', 'intent': 'ask'})
    first = post(agent, '保持暂停，只比较刚才两套，不找新房，不重新算通勤。').json()
    assert first['conversation_agent']['final_answer_valid']
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    agent.actions.append({'action': 'answer', 'reply': '请提供已展示的两条广告标识。', 'intent': 'ask'})
    result = post(agent, '刚才那两条', revision=first['preference_revision']).json()
    assert result['conversation_agent']['tool_calls'] == 0
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


def test_final_timeout_renders_two_source_bound_options_from_three_measured(agent, monkeypatch):
    from dataclasses import replace

    from test_rental_comparison_diversity import comparison_fixture

    from api.domain.conversation_agent import SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.search import ListingSearchRequest
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools
    from api.services.search import _projection_metadata
    sample, rows = comparison_fixture()
    rows[1] = rows[1].model_copy(update={'address': 'Independent Road 1'})
    resolver = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        selected = resolver(*args, **kwargs)
        return replace(selected, served=replace(selected.served, policy={**selected.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'conversation_prompt_payload_mode': 'compact_schema_v1'}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = sample.state.model_copy(update={'revision': 0}).model_dump(mode='json')
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall address')
            self.search_result = sample.search_result.model_copy(update={
                'listings': tuple(rows), 'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status': 'succeeded', 'catalog_revision': self.search_result.projection.catalog_revision,
                'binding': {'task_id': str(agent.task)},
                'listings': [self.card(row) for row in rows]}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    def check(*args, **kwargs):
        row = next(row for row in rows if row.listing_id == kwargs['listing_id'])
        return {'status': 'succeeded', 'measured_reference_route': True,
            'measurement_scope': 'reference_endpoints_not_property_doorstep',
            'binding': {'task_id': str(agent.task), 'listing_id': str(row.listing_id),
                'observation_id': str(row.observation_id), 'catalog_revision': kwargs['catalog_fence'],
                'preference_revision': 0},
            'origin_reference': {'label': 'Station A'},
            'destination_reference': {'label': 'NUS University Hall', 'address': 'NUS University Hall address'},
            'route': {'mode': 'transit', 'travel_at': '2026-10-28T08:30:00+08:00',
                'expires_at': '2099-01-01T00:00:00+00:00',
                'itineraries': [{'total_seconds': 840, 'walking_seconds': 120, 'transfers': 0, 'legs': []}]}}
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', check)
    runtime = rental_chat.AgentRuntime
    class FinalTimeout(runtime):
        def generate_structured(self, **kwargs):
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                agent.calls.append(kwargs)
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
            return super().generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', FinalTimeout)
    agent.actions.append({'action': 'tools', 'intent': 'preview', 'calls': [{'tool': 'listings.search'}]})
    mid = uuid4().hex
    message = '请先比较两套的房间条件和公共交通'
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    assert body['advisor']['candidate_ids'] == [str(row.listing_id) for row in rows[:2]]
    assert rows[0].address in body['reply'] and rows[1].address in body['reply']
    assert rows[2].address not in body['reply'] and '3.' not in body['reply']
    assert body['reply'].count('广告月租S$1300') == 2
    assert body['conversation_agent']['model_calls'] == 3 and body['conversation_agent']['tool_calls'] == 2
    before = len(agent.calls)
    assert post(agent, message, message_id=mid).json()['replayed'] and len(agent.calls) == before
