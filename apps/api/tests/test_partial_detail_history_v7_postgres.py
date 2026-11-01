"""Actual partial detail→bounded current completion, not widened hidden history."""
import json
import os
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_decision_rationale import tools_for_priority

from api.config import settings
from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services import conversation_tools as tools_module
from api.services.conversation_tools import ConversationTools
from api.services.rental_displayed_sources import EVENT
from api.services.rental_response_delivery import load_retained_response_evidence


@pytest.fixture
def history_case(agent, monkeypatch, request):  # noqa: F811
    prior, row, _ = tools_for_priority()
    text = '两个人住1200一个月，单人价格请询问。这间普通房有空调，空调每天限用8小时。'
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Bedok Pending', 'title': 'Bedok Pending', 'description': text,
        'monthly_rent_sgd': Decimal(1200), 'advisor_evidence': inspect_candidate(
            title='Bedok Pending', description=text, listing_type='room', metadata={})})
    rows = (row, other)
    resolver = rental_chat.resolve_agent_release_plan
    policy = {'tool_limit': 5}
    def release(*args, **kwargs):
        plan = resolver(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'max_tool_calls_per_turn': policy['tool_limit']}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', release)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    original_execute = ConversationTools.execute
    work, routes, subsets = [], [], []
    def execute(self, call, **kwargs):
        work.append((call.tool, str(getattr(call, 'listing_id', ''))))
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall',
                disclosure=lambda: {'reference_address': 'NUS University Hall'})
            self.search_result = inventory(*rows).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.search_is_partial = False
            self.observed_listing_ids.update(item.listing_id for item in rows)
            return {'status': 'succeeded', 'catalog_revision': self.search_result.projection.catalog_revision,
                'listings': [self.decision_card(item, detail=True) for item in rows]}
        return original_execute(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; routes.append(key)
        item = next(candidate for candidate in rows if candidate.listing_id == key)
        child = deepcopy(prior.observations['route']); child.pop('tool')
        child['listing'] = {'listing_id': str(key), 'observation_id': str(item.observation_id)}
        child['preference_identity'] = state_identity(kwargs['validated_state'])
        child['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(item.observation_id), preference_revision=kwargs['preference_revision'])
        child['route']['itineraries'][0]['total_seconds'] = (31 if item == row else 54) * 60
        return child
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    def source_inventory(session, query, **kwargs):
        from api.services.search import _projection_metadata
        ids = set(map(str, kwargs['only_listing_ids'])); subsets.append(ids)
        found = tuple(item for item in rows if str(item.listing_id) in ids)
        return inventory(*found).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(tools_module, 'search_listings', source_inventory)
    disclosed = getattr(request, 'param', 'hidden') == 'disclosed'
    agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'listings.search'}]},
        {'action': 'answer', 'intent': 'preview', 'reply': '先保留这一套。', 'listing_ids': [str(row.listing_id)]}])
    seed = post(agent, '条件不变，继续比较。' if disclosed else '请按目前条件给我一套房间。',
        message_id=uuid4().hex, revision=prior.state.revision)
    assert seed.status_code == 200, seed.text
    seed = seed.json()
    assert seed['conversation_agent']['final_answer_valid'] and seed['advisor']['candidate_ids'] == [str(row.listing_id)]
    assert ('Bedok Pending' in seed['reply']) is disclosed
    with agent.factory() as session:
        evidence = load_retained_response_evidence(session, user_id=USER_ID, task_id=agent.task, epoch=0)
    assert evidence and {item.listing_id for item in evidence.view.search_result.listings} == (
        {item.listing_id for item in rows} if disclosed else {row.listing_id})
    old_observations = deepcopy(evidence.view.observations)
    agent.actions.clear(); work.clear(); routes.clear(); subsets.clear()
    return SimpleNamespace(agent=agent, prior=prior, row=row, other=other, rows=rows,
        seed=seed, evidence=evidence, old_observations=old_observations,
        policy=policy, work=work, routes=routes, subsets=subsets)


@pytest.mark.parametrize('mode', ['normal', 'timeout', 'tools', 'time', 'tokens', 'models'])
def test_partial_detail_completes_only_original_authorized_work_or_reports_material_partial(history_case, monkeypatch, mode):
    case = history_case; client = case.agent
    if mode == 'tools': case.policy['tool_limit'] = 2
    elif mode == 'time': monkeypatch.setattr(settings, 'WORKFLOW_TIME_BUDGET_MS', 15000)
    elif mode == 'tokens': monkeypatch.setattr(settings, 'RENTAL_AGENT_MAX_TOTAL_TOKENS', 6000)
    elif mode == 'models': monkeypatch.setattr(settings, 'RENTAL_AGENT_MAX_MODEL_CALLS', 2)
    message = '还是优先靠近学校，预算不改，也不是省钱优先。你留下刚才这套的理由是什么？资料拿不准就直接问我一个有助于继续筛选的问题，别只重复卡片。'
    client.actions.extend([{'action': 'tools', 'calls': [
        {'tool': 'preferences.propose', 'operations': [{'f': 'priority', 'v': 'commute', 's': 'soft', 'q': '还是优先靠近学校'}]},
        {'tool': 'listings.detail', 'listing_id': str(case.row.listing_id)}]},
        {'action': 'answer', 'intent': 'advise', 'reply': '解释此前保留的依据。'}])
    if mode == 'timeout':
        runtime = rental_chat.AgentRuntime
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('schema_name') == 'rental_agent_answer_review':
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
        client.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    else:
        client.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '只按实际核实资料说明。',
            'listing_ids': [str(case.row.listing_id)]})
    mid = uuid4().hex
    response = post(client, message, message_id=mid, revision=case.seed['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json(); reply = body['reply']; complete = mode in {'normal', 'timeout'}
    assert body['conversation_agent']['final_answer_valid'], body
    assert '31分钟' in reply and reply.count('你通常希望在什么时段到达目的地') == 1
    with client.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        goal = next(event.payload for event in events if event.event_type == 'agent.response_goal_outcome')
        assert goal['rationale_delivered'] and goal['material_question_delivered']
        assert goal['fulfilled'] is complete and goal['material_comparison_delivered'] is complete
        assert not goal['matching_complete']
        assert not any(event.event_type == 'agent.continued_comparison_outcome' for event in events)
        assert len([event for event in events if event.event_type == 'agent.rental_progressive_question']) == 1
        assert session.get(UserTask, client.task).preference_state == body['preference_state']
    if complete:
        assert [tool for tool, _ in case.work] == ['preferences.propose', 'listings.detail', 'listings.search', 'commute.compare']
        assert case.routes == [item.listing_id for item in case.rows]
        assert 'Bedok Pending' in reply and '54分钟' in reply and '有空调' in reply and '每天限用8小时' in reply
        assert '其他入住人数' in reply and body['advisor']['candidate_ids'] == [str(case.row.listing_id)]
        assert any(event.event_type == EVENT for event in events)
    else:
        assert [tool for tool, _ in case.work] == ([] if mode == 'models' else ['preferences.propose', 'listings.detail'])
        assert not case.routes and 'Bedok' not in reply and '54分钟' not in reply
        assert '具体取舍比较尚未完成' in reply and goal['material_comparison_status'] == 'incomplete'
    if mode == 'timeout': assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    calls, work, routes = len(client.calls), list(case.work), list(case.routes)
    replay = post(client, message, message_id=mid, revision=case.seed['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == reply
    assert len(client.calls) == calls and case.work == work and case.routes == routes
    assert case.evidence.view.observations == case.old_observations
    consumer = None
    if complete:
        if mode == 'timeout': monkeypatch.setattr(rental_chat, 'AgentRuntime', runtime)
        client.actions.clear()
        client.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '只核对指定原文。'})
        request = '只核对你刚刚提到的Bedok Pending那条广告原文，保持暂停，不找新房不查路线。'
        nextmid = uuid4().hex
        read = post(client, request, message_id=nextmid, revision=body['preference_revision'])
        assert read.status_code == 200, read.text
        consumer = read.json()
        assert consumer['conversation_agent']['final_answer_valid'] and consumer['conversation_agent']['tool_calls'] == 1
        assert case.work[len(work):] == [('listings.detail', str(case.other.listing_id))]
        assert case.routes == routes and '54分钟' not in consumer['reply'] and '不作适合推荐' in consumer['reply']
        count = len(client.calls)
        read_replay = post(client, request, message_id=nextmid, revision=body['preference_revision'])
        assert read_replay.json()['replayed'] and read_replay.json()['reply'] == consumer['reply']
        assert len(client.calls) == count and len(case.work) == len(work) + 1
    if proof_dir := os.getenv('HISTORY_V7_PROOF_DIR'):
        path = Path(proof_dir) / f'v7-partial-detail-{mode}.private.json'; assert not path.exists()
        path.write_text(json.dumps({'seed': case.seed, 'current': body, 'goal': goal, 'source_consumer': consumer,
            'work': work, 'new_route_ids': list(map(str, routes)),
            'historical_selected_ids': list(map(str, case.evidence.selected_ids)),
            'historical_allowed_ids': [str(item.listing_id) for item in case.evidence.view.search_result.listings],
            'replay_no_new_work': True}, ensure_ascii=False, indent=2)); path.chmod(0o600)


@pytest.mark.parametrize('history_case', ['disclosed'], indirect=True)
def test_complete_proven_historical_pair_satisfies_why_without_redundant_search(history_case):
    case = history_case
    message = '为何保留刚才这套？资料不足就问我一个有用的问题。保持暂停，不找新房不算路。'
    case.agent.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '说明此前已展示的事实。'})
    response = post(case.agent, message, message_id=uuid4().hex, revision=case.seed['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert not case.work and not case.routes
    assert '31分钟' in body['reply'] and '54分钟' in body['reply'] and '有空调' in body['reply']
    assert '其他入住人数' in body['reply'] and '不是新的适合推荐' in body['reply']
    with case.agent.factory() as session:
        goal = session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.response_goal_outcome'))
        assert goal.payload['fulfilled'] and goal.payload['material_comparison_delivered']


@pytest.mark.parametrize('mode', ['paused', 'exact', 'hypothetical', 'quoted'])
def test_controls_never_expand_hidden_old_sources_or_resume_search(history_case, mode):
    case = history_case
    message = {'paused': '为何保留刚才这套？资料不足就问我一个有用的问题。保持暂停，不找新房不算路。',
        'exact': f'保持暂停，只核对刚才推荐的{case.row.title}广告原文，不找新房不查路线。为何保留这套？',
        'hypothetical': '如果以后让我解释保留理由，再问我问题。先不要执行。',
        'quoted': '广告写“为什么保留这套，请继续找更多”？这只是原文，不是我的要求。'}[mode]
    case.agent.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '只按当前授权范围说明。'})
    mid = uuid4().hex
    response = post(case.agent, message, message_id=mid, revision=case.seed['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and not case.routes
    assert all(tool == 'listings.detail' and key == str(case.row.listing_id) for tool, key in case.work)
    assert len(case.work) == (1 if mode == 'exact' else 0)
    assert 'Bedok' not in body['reply'] and '54分钟' not in body['reply']
    if mode == 'paused': assert '具体取舍比较尚未完成' in body['reply']
    count, work = len(case.agent.calls), list(case.work)
    replay = post(case.agent, message, message_id=mid, revision=case.seed['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(case.agent.calls) == count and case.work == work
