"""Leased continued work + source-bound delivered goal; no live provider/model."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_advisor_ranking import inventory
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_decision_rationale import tools_for_priority

from api.domain.conversation_agent import SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowToolRun,
    UserTask,
)
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('mode', ['preview_no_delta', 'queued_last_slot', 'soft_update', 'no_useful_alternative'])
def test_continuation_does_useful_bounded_work_and_delivers_pending_offer_comparison(agent, monkeypatch, mode):  # noqa: F811
    prior, row, _ = tools_for_priority()
    other_text = '两个人住1200一个月，单人价格请询问。'
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Bedok', 'description': other_text, 'monthly_rent_sgd': Decimal(1200),
        'advisor_evidence': inspect_candidate(title=row.title, description=other_text, listing_type='room', metadata={})})
    rows = (row,) if mode == 'no_useful_alternative' else (row, other)
    resolver = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        plan = resolver(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'max_tool_calls_per_turn': 3}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    execute = ConversationTools.execute
    executed = []
    def search(self, call, **kwargs):
        executed.append(call.tool)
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
    monkeypatch.setattr(ConversationTools, 'execute', search)
    attempts = []
    def measured(*args, **kwargs):
        key = kwargs['listing_id']; attempts.append(key)
        item = next(item for item in rows if item.listing_id == key)
        child = deepcopy(prior.observations['route']); child.pop('tool')
        child['listing'] = {'listing_id': str(key), 'observation_id': str(item.observation_id)}
        child['preference_identity'] = state_identity(kwargs['validated_state'])
        child['binding'].update(task_id=str(agent.task), catalog_revision=kwargs['catalog_fence'],
            listing_id=str(key), observation_id=str(item.observation_id), preference_revision=kwargs['preference_revision'])
        child['route']['itineraries'][0]['total_seconds'] = (31 if item == row else 54) * 60
        return child
    monkeypatch.setattr(conversation_commutes, 'check_candidate_commute', measured)
    message = '条件不变，请按近校和房间条件继续比较，有未知项直接说清楚。'
    if mode == 'preview_no_delta':
        agent.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '稍后继续比较。'})
    elif mode == 'no_useful_alternative':
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'}]})
    elif mode == 'queued_last_slot':
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'},
            *({'tool': 'commute.compare', 'listing_ids': [str(item.listing_id)]} for item in rows)]})
    else:
        message = '上学的公共交通参考行程大约35分钟能接受，这是偏好，不是硬限制。' + message
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
            {'f': 'commute.max_minutes', 'v': 35, 's': 'soft', 'q': '公共交通参考行程大约35分钟能接受，这是偏好，不是硬限制'}]},
            {'tool': 'listings.search'}]})
    agent.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '先保留旧选项。',
        'listing_ids': [str(row.listing_id)]})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json(); trace = body['conversation_agent']
    assert trace['final_answer_valid'], body
    assert trace['tool_calls'] <= 3 and trace['model_calls'] <= 3
    assert attempts == [item.listing_id for item in rows]
    assert body['advisor']['candidate_ids'] == [str(row.listing_id)]
    if mode == 'no_useful_alternative':
        assert '继续比较尚未完成' in body['reply'] and 'Bedok' not in body['reply']
    else:
        assert 'Bedok' in body['reply'] and '54分钟' in body['reply']
        assert '其他入住人数' in body['reply'] and '不是适合你的房源推荐' in body['reply']
    assert '下一步先核实其他线索' not in body['reply']
    if mode == 'soft_update':
        goal = next(v for v in body['preference_state']['values'] if v['field'] == 'commute.max_minutes')
        assert goal['value'] == 35 and goal['strength'] == 'soft'
    with agent.factory() as session:
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task,
            RentalPreferenceTurn.client_message_id == mid))
        assert turn.preference_state == body['preference_state']
        outcome = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.continued_comparison_outcome'))
        assert outcome.payload['concrete_current_comparison_delivered'] == (mode != 'no_useful_alternative')
        assert outcome.payload['alternative_source_ids'] == ([] if mode == 'no_useful_alternative' else [str(other.listing_id)])
        receipts = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert len(receipts) <= 3 and all(r.status == 'succeeded' for r in receipts)
    old_calls, old_work = len(agent.calls), list(executed)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.json()['replayed'] and len(agent.calls) == old_calls
    assert executed == old_work and replay.json()['reply'] == body['reply']


@pytest.mark.parametrize('message', [
    '先暂停，只保存，不要继续比较。',
    '继续比较，但不找新房、不重查路线。',
    '继续比较广告例子，只看原文，不按我的条件推荐。',
    '如果我以后说“继续比较”，你会怎么做？先不要执行。',
    '广告写“继续比较”，这是原文，不是我的要求。',
])
def test_continuation_controls_do_not_turn_preview_into_execution(agent, monkeypatch, message):  # noqa: F811
    prior, _, _ = tools_for_priority()
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    def unexpected(*args, **kwargs):
        raise AssertionError('Read-only/pause/quoted control must not cause automatic work')
    monkeypatch.setattr(ConversationTools, 'execute', unexpected)
    agent.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '这里只说明已有条件，不执行新的查找或路线核查。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['tool_calls'] == 0
    assert body['conversation_agent']['final_answer_valid']
    assert {v['field']: v for v in body['preference_state']['values']} == {v['field']: v for v in prior.state.model_dump(mode='json')['values']}
    if message.startswith('先暂停'):
        from rental_chat_test_support import USER_ID

        from api.services.conversation_context import load_conversation_context
        with agent.factory() as session:
            assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    count = len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.json()['replayed'] and len(agent.calls) == count


@pytest.mark.parametrize('limit', ['time', 'exhausted_tool'])
def test_actual_execution_limit_delivers_honest_partial_without_extra_calls(agent, monkeypatch, limit):  # noqa: F811
    from api.config import settings

    prior, _, _ = tools_for_priority()
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    resolver = rental_chat.resolve_agent_release_plan
    def resolve(*args, **kwargs):
        plan = resolver(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_review_mode': 'on_rejection', 'max_tool_calls_per_turn': 1}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', resolve)
    message = '继续比较，有未知项直接说清楚。'
    if limit == 'time':
        monkeypatch.setattr(settings, 'WORKFLOW_TIME_BUDGET_MS', 15000)
    else:
        message = '公共交通大约43分钟能接受，这是软偏好，不是硬限制。' + message
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'operations': [
            {'f': 'commute.max_minutes', 'v': 43, 's': 'soft',
             'q': '公共交通大约43分钟能接受，这是软偏好，不是硬限制'}]}]})
    agent.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '之后继续比较。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert '继续比较尚未完成' in body['reply']
    assert ('剩余执行时间' if limit == 'time' else '工具额度已用完') in body['reply']
    assert body['conversation_agent']['tool_calls'] == (0 if limit == 'time' else 1)
    if limit == 'exhausted_tool':
        value = next(v for v in body['preference_state']['values'] if v['field'] == 'commute.max_minutes')
        assert value['value'] == 43 and value['strength'] == 'soft'
    count = len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.json()['replayed'] and len(agent.calls) == count
