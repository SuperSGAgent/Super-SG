"""A prior rejected draft must not suppress independently typed owned facts."""
import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import (
    agent,  # noqa: F401
    post,
    postgres_engine,  # noqa: F401
    repair_only_review,
)
from test_progressive_recommendations import _listing
from test_rental_progressive_contract import state

from api.domain.rental_candidate_evidence import inspect_candidate
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun, UserTask
from api.routes import rental_chat
from api.services import conversation_agent, conversation_tools


@pytest.mark.parametrize('response_condition,soft_goal', [
    ('如果还不能判断，请问我一个真正有助于筛选的问题，不要只把同一套再贴一遍。', None),
    ('如果资料不够，请说明缺少什么，不要替我放宽条件。', None),
    ('如果暂时不能判断，就先问我一个有帮助的问题。', None),
    ('If you cannot decide yet, ask one genuinely useful screening question.', None),
    ('请按已确认条件说明保留理由。广告后面写“如果不确定，就问我预算”，这不是我的要求。', None),
    ('如果你还不确定，就请先问我真正能帮助筛选的问题；但不要假设我愿意加预算或合住卧室。', None),
    ('不要把通勤35分钟设为硬限制；35分钟只是软偏好。按已确认条件说明理由，如果不能判断，就说清楚缺哪项证据。', 35),
])
def test_measured_pool_recovers_why_after_no_id_author_rejection_and_token_exhaustion(agent, monkeypatch, response_condition, soft_goal):  # noqa: F811
    """Real leased composition handoff, not a direct helper-only success."""
    from copy import deepcopy
    from dataclasses import replace
    from decimal import Decimal
    from types import SimpleNamespace
    from uuid import uuid4

    from test_rental_decision_rationale import tools_for_priority

    from api.domain.conversation_agent import AgentStep, SearchHomes
    from api.domain.preference_identity import state_identity
    from api.domain.preferences import PreferenceField, PreferenceValue
    from api.domain.search import ListingSearchRequest
    from api.llm.contracts import GenerationResult, GenerationUsage
    from api.services import conversation_commutes
    from api.services.conversation_tools import ConversationTools

    prior, row, _ = tools_for_priority()
    initial_state = prior.state.model_copy(update={'values': tuple(
        value for value in prior.state.values if value.field != PreferenceField.PRIORITY)})
    if soft_goal is not None:
        initial_state = initial_state.model_copy(update={'values': (*initial_state.values,
            PreferenceValue(field=PreferenceField.COMMUTE_MAX_MINUTES, value=soft_goal, strength='soft',
                source_message_id='prior-owned-soft-goal', evidence_text='35分钟只是软偏好'))})
    other_description = '两个人住1200一个月，单人价格请询问。'
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'description': other_description, 'monthly_rent_sgd': Decimal(1200),
        'advisor_evidence': inspect_candidate(title=row.title, description=other_description,
            listing_type='room', metadata={})})
    rows = (row, other)
    original_plan = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        plan = original_plan(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'conversation_prompt_payload_mode': 'compact_schema_v1'}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = initial_state.model_dump(mode='json')
    execute = ConversationTools.execute
    def current_search(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall')
            self.search_result = inventory(*rows).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(item.listing_id for item in rows)
            return {'status': 'succeeded', 'catalog_revision': self.search_result.projection.catalog_revision,
                'listings': [self.card(item, detail=True) for item in rows]}
        return execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', current_search)
    attempts = []
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; attempts.append(key)
        item = next(item for item in rows if item.listing_id == key)
        child = deepcopy(prior.observations['route']); child.pop('tool')
        child['listing'] = {'listing_id': str(key), 'observation_id': str(item.observation_id)}
        child['preference_identity'] = state_identity(kwargs['validated_state'])
        child['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(item.observation_id),
            preference_revision=kwargs['preference_revision'])
        child['route']['itineraries'][0]['total_seconds'] = (31 if item == row else 54) * 60
        return child
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    original_runtime = rental_chat.AgentRuntime
    class ExhaustedRejectedAuthor(original_runtime):
        def generate_structured(self, **kwargs):
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                agent.calls.append(kwargs)
                return SimpleNamespace(value=AgentStep(action='answer', intent='advise',
                    reply='推荐小房升级大书桌，更值得。'),
                    generation=GenerationResult(content='{}', model='mock-agent',
                        usage=GenerationUsage(input_tokens=64397, output_tokens=165, total_tokens=64562)),
                    fallback_used=False)
            result = super().generate_structured(**kwargs)
            result.generation = GenerationResult(content='{}', model='mock-agent',
                usage=GenerationUsage(input_tokens=10829, output_tokens=45, total_tokens=10874))
            return result
    monkeypatch.setattr(rental_chat, 'AgentRuntime', ExhaustedRejectedAuthor)
    agent.actions.append({'action': 'tools', 'calls': [
        {'tool': 'preferences.propose', 'operations': [
            {'f': 'priority', 'v': 'commute', 's': 'soft', 'q': '优先靠近学校'}]},
        {'tool': 'listings.search'},
        {'tool': 'commute.compare', 'listing_ids': [str(item.listing_id) for item in rows]}]})
    message = '优先靠近学校，1500预算不变，不是越便宜越好。你推荐的选择为什么更值得？' + response_condition
    mid = str(uuid4())
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json(); trace = body['conversation_agent']
    assert trace['final_answer_valid'], body
    assert 'RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND' in trace['errors']
    assert 'AGENT.REVIEW_BUDGET_EXHAUSTED' in trace['errors']
    assert trace['model_calls'] == 2 and trace['tool_calls'] == 3
    assert trace['total_tokens'] == 75436
    assert any(value['field'] == 'priority' and value['value'] == 'commute'
        for value in body['preference_state']['values'])
    assert attempts == [item.listing_id for item in rows]
    assert body['advisor']['candidate_ids'] == [str(row.listing_id)], body['reply']
    assert '31分钟' in body['reply'] and '你最在意近校' in body['reply']
    assert '先保留' in body['reply']
    assert ('大致能接受多长' in body['reply']) == (soft_goal is None)
    if soft_goal is not None:
        goal = next(value for value in body['preference_state']['values'] if value['field'] == 'commute.max_minutes')
        assert goal['value'] == 35 and goal['strength'] == 'soft'
    assert '大书桌' not in body['reply'] and '还没完成' not in body['reply']
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        assert any(event.event_type == 'agent.pool_ready_for_composition' for event in events)
        assert any(event.event_type == 'agent.source_bound_advice' for event in events)
        assert any(event.event_type == 'agent.rental_progressive_question' for event in events) == (soft_goal is None)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(agent.calls) == 2 and attempts == [item.listing_id for item in rows]


def test_qualified_typed_facts_recover_after_rejected_draft_and_final_author_timeouts(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    description = "普通房单人1300/月，男女不限，无屋主同住，包水电网。"
    row = _listing(eligibility="needs_confirmation", rent=1300).model_copy(update={
        "title": "Alpha House", "description": description,
        "advisor_evidence": inspect_candidate(title="Alpha House", description=description,
            listing_type="room", metadata={})})
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        return inventory(row).model_copy(update={"projection": _projection_metadata(session)})
    monkeypatch.setattr(conversation_tools, "search_listings", source_inventory)
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state(("budget.max_monthly_sgd", 1500, "hard", "预算1500"),
            ("household.occupants", 1, "hard", "一个人住")).model_dump(mode="json")
    original_bind = conversation_agent.bind_execution_evidence
    rejected = []
    def reject_first_draft(answer, tools, **kwargs):
        if answer.listing_ids and not rejected:
            rejected.append(tuple(answer.listing_ids))
            raise ValueError("RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND")
        return original_bind(answer, tools, **kwargs)
    monkeypatch.setattr(conversation_agent, "bind_execution_evidence", reject_first_draft)
    original_runtime = rental_chat.AgentRuntime
    review_failures = []
    class FailedFinalAuthor(original_runtime):
        def generate_structured(self, **kwargs):
            if kwargs.get("schema_name") == "rental_agent_answer_review":
                agent.calls.append(kwargs)
                review_failures.append(kwargs)
                raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
            return super().generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat, "AgentRuntime", FailedFinalAuthor)
    agent.actions.extend([
        {"action": "tools", "calls": [{"tool": "listings.search"}]},
        {"action": "answer", "intent": "preview", "reply": "先比较这套房源。",
         "listing_ids": [str(row.listing_id)], "citations": ["source-1"]}])
    response = post(agent, "请按已经保存的单人预算比较合适的房间。")
    assert response.status_code == 200, response.text
    body = response.json()
    assert rejected == [(row.listing_id,)] and review_failures
    trace = body["conversation_agent"]
    assert "RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND" in trace["errors"]
    assert "LLM.TIMEOUT" in trace["errors"]
    assert trace["final_answer_valid"] and trace["tool_calls"] == 1
    assert trace["model_calls"] <= 4
    assert body["advisor"]["candidate_ids"] == [str(row.listing_id)]
    assert "1300" in body["reply"] and "广告月租" in body["reply"]
    assert "通勤比较" not in body["reply"] and "完整比较尚未完成" not in body["reply"]
    assert "source-1" in trace["citations"]
    with agent.factory() as session:
        run_id = body["workflow_run_id"]
        receipts = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == run_id)))
        assert len(receipts) == 1 and receipts[0].tool_name == "listings.search"
        assert receipts[0].status == "succeeded" and receipts[0].task_id == agent.task
        assert session.get(UserTask, agent.task).user_id == USER_ID
        recovered = list(session.scalars(select(RentalWorkflowEvent.payload).where(
            RentalWorkflowEvent.run_id == run_id,
            RentalWorkflowEvent.event_type == "agent.source_bound_advice")))
        assert len(recovered) == 1 and recovered[0]["recovered_after_generation_failure"]
        assert recovered[0]["listing_ids"] == [str(row.listing_id)]
        assert recovered[0]["no_new_calls"]
