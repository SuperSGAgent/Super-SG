"""Native current read why delivery and next-turn exact disclosed-source read."""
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

from api.domain.conversation_agent import ReadHome, SearchHomes
from api.domain.preference_identity import state_identity
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.search import ListingSearchRequest
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services import conversation_commutes
from api.services import conversation_tools as tools_module
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools
from api.services.rental_displayed_sources import EVENT


@pytest.mark.parametrize('mode', ['normal', 'timeout'])
def test_native_owned_why_current_material_facts_then_only_named_source(agent, monkeypatch, mode):  # noqa: F811
    prior, row, _ = tools_for_priority()
    text = '两个人住1200一个月，单人价格请询问。这间普通房有空调，空调每天限用8小时。'
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
        'address': 'Bedok Pending', 'title': 'Bedok Pending', 'description': text,
        'monthly_rent_sgd': Decimal(1200), 'advisor_evidence': inspect_candidate(
            title='Bedok Pending', description=text, listing_type='room', metadata={})})
    rows = (row, other)
    resolver = rental_chat.resolve_agent_release_plan
    def release(*args, **kwargs):
        plan = resolver(*args, **kwargs)
        return replace(plan, served=replace(plan.served, policy={**plan.served.policy,
            'conversation_route_tool_enabled': True, 'conversation_review_mode': 'on_rejection',
            'max_tool_calls_per_turn': 3}))
    monkeypatch.setattr(rental_chat, 'resolve_agent_release_plan', release)
    with agent.factory.begin() as session:
        session.get(UserTask, agent.task).preference_state = prior.state.model_dump(mode='json')
    original_execute = ConversationTools.execute
    work, routes = [], []
    def execute(self, call, **kwargs):
        work.append(call.tool)
        if isinstance(call, SearchHomes):
            from api.services.search import _projection_metadata
            self.search_request = ListingSearchRequest(destination_anchors=('NUS',))
            self.search_locality = SimpleNamespace(reference_address='NUS University Hall')
            self.search_result = inventory(*rows).model_copy(update={'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.observed_listing_ids.update(item.listing_id for item in rows)
            return {'status': 'succeeded', 'catalog_revision': self.search_result.projection.catalog_revision,
                'listings': [self.card(item, detail=True) for item in rows]}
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
    # Current reads have independent explicit authority. The why goal adds no
    # extra discovery, route, detail or write beyond this authorized work.
    message = '条件不变，请查房源和路线。为何保留这套？资料不足就问我一个有用的问题。'
    agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'}]})
    if mode == 'timeout':
        runtime = rental_chat.AgentRuntime
        class TimeoutFinalAuthor(runtime):
            def generate_structured(self, **kwargs):
                if kwargs.get('schema_name') == 'rental_agent_answer_review':
                    raise LLMRuntimeError(LLMErrorCode.TIMEOUT)
                return super().generate_structured(**kwargs)
        monkeypatch.setattr(rental_chat, 'AgentRuntime', TimeoutFinalAuthor)
    agent.actions.append(LLMRuntimeError(LLMErrorCode.TIMEOUT) if mode == 'timeout' else
        {'action': 'answer', 'intent': 'preview', 'reply': '先保留这一套。', 'listing_ids': [str(row.listing_id)]})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200, response.text
    body = response.json(); reply = body['reply']
    assert body['conversation_agent']['final_answer_valid'], body
    assert 'Bedok Pending' in reply and '54分钟' in reply and '31分钟' in reply
    assert '待核线索1广告明确写有空调' in reply and '每天限用8小时' in reply
    assert '其他入住人数' in reply and '不是适合你的房源推荐' in reply
    assert body['advisor']['candidate_ids'] == [str(row.listing_id)]
    assert work == ['listings.search', 'commute.compare'] and routes == [item.listing_id for item in rows]
    assert {value['field']: value for value in body['preference_state']['values']} == {
        value['field']: value for value in prior.state.model_dump(mode='json')['values']}
    if mode == 'timeout': assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
    with agent.factory() as session:
        events = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        assert not any(e.event_type == 'agent.continued_comparison_outcome' for e in events)
        displayed = next(e for e in events if e.event_type == EVENT)
        assert any(source['listing_id'] == str(other.listing_id) for source in displayed.payload['sources'])
        questions = [e for e in events if e.event_type == 'agent.rental_progressive_question']
        assert len(questions) == 1
        turn = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert turn.assistant_reply == reply
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']
        refs = load_conversation_context(session, user_id=USER_ID, task_id=agent.task).historical_candidate_refs
        assert any(ref['listing_id'] == str(other.listing_id) and ref['previously_selected'] == 'false' for ref in refs)
    old_work, old_routes, old_models = list(work), list(routes), len(agent.calls)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.json()['replayed'] and replay.json()['reply'] == reply
    assert work == old_work and routes == old_routes and len(agent.calls) == old_models

    reads, requested_ids = [], []
    def only_named(self, call, **kwargs):
        assert isinstance(call, ReadHome) and call.listing_id == other.listing_id
        reads.append(call.listing_id)
        return original_execute(self, call, **kwargs)
    def source_inventory(session, request, **kwargs):
        from api.services.search import _projection_metadata
        requested_ids.append(tuple(map(str, kwargs['only_listing_ids'])))
        return inventory(other).model_copy(update={'projection': _projection_metadata(session)})
    monkeypatch.setattr(ConversationTools, 'execute', only_named)
    monkeypatch.setattr(tools_module, 'search_listings', source_inventory)
    if mode == 'timeout': monkeypatch.setattr(rental_chat, 'AgentRuntime', runtime)
    agent.actions.clear()
    agent.actions.append({'action': 'answer', 'intent': 'advise', 'reply': '只核对指定原文。'})
    next_mid = uuid4().hex
    request = '只核对你刚刚提到的Bedok Pending那条广告原文，保持暂停，不找新房不查路线。'
    response = post(agent, request, message_id=next_mid, revision=body['preference_revision'])
    assert response.status_code == 200, response.text
    consumer = response.json()
    assert consumer['conversation_agent']['final_answer_valid'] and consumer['conversation_agent']['tool_calls'] == 1
    assert reads == [other.listing_id] and routes == old_routes and work == old_work
    # The existing detail implementation reloads the bounded historical subset;
    # only the named detail is executed, observed and disclosed.
    assert len(requested_ids) == 1 and set(requested_ids[0]) == {str(item.listing_id) for item in rows}
    assert text in consumer['reply'].replace('\n', '') and '54分钟' not in consumer['reply']
    assert consumer['advisor']['candidate_ids'] == [str(other.listing_id)]
    assert '不作适合推荐' in consumer['reply']
    count = len(agent.calls)
    replay = post(agent, request, message_id=next_mid, revision=body['preference_revision'])
    assert replay.json()['replayed'] and replay.json()['reply'] == consumer['reply']
    assert len(agent.calls) == count and reads == [other.listing_id]
    if proof_dir := os.getenv('OWNED_WHY_V6_PROOF_DIR'):
        path = Path(proof_dir) / f'v6-owned-why-native-{mode}.private.json'
        assert not path.exists()
        path.write_text(json.dumps({'producer': body, 'consumer': consumer,
            'producer_work': old_work, 'producer_route_listing_ids': list(map(str, old_routes)),
            'consumer_read_listing_ids': list(map(str, reads)),
            'consumer_internal_historical_revalidation_ids': requested_ids,
            'producer_replay_no_new_work': True, 'consumer_replay_no_new_work': True,
            'provider_and_model': 'mocked; no live external requests',
            'source_event': displayed.payload,
            'existing_v5_closure_unchanged': True}, ensure_ascii=False, indent=2))
        path.chmod(0o600)
