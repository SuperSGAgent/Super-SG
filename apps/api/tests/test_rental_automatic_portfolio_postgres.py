"""Actual leased tool/SQL/replay path: normal and forced final-generation failure agree."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_automatic_portfolio_delivery import portfolio_fixture

from api.domain.conversation_agent import CompareCommutes, SearchHomes
from api.domain.preference_identity import state_identity
from api.llm.contracts import (
    GenerationResult,
    GenerationUsage,
    LLMErrorCode,
    LLMRuntimeError,
)
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowToolRun,
    UserTask,
)
from api.routes import rental_chat
from api.services.conversation_tools import ConversationTools


def install_current_portfolio(agent, monkeypatch):  # noqa: F811
    template, rows = portfolio_fixture()
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = template.state.model_dump(mode='json')
        task.preference_revision = template.state.revision
    original = ConversationTools.execute
    calls = []
    def execute(self, call, **kwargs):
        if isinstance(call, SearchHomes):
            from api.services.rental_search import search_request_for_preferences
            from api.services.search import _projection_metadata
            calls.append('listings.search')
            self.search_request = search_request_for_preferences(self.state)
            self.search_result = template.search_result.model_copy(update={'listings': (rows[0], rows[2], rows[1]),
                'projection': _projection_metadata(kwargs['session'])})
            self.search_identity = state_identity(self.state)
            self.search_is_partial = False
            self.search_locality = SimpleNamespace(reference_address='NUS reference')
            self.observed_listing_ids.update(row.listing_id for row in rows)
            return {'status': 'succeeded', 'total': 3, 'listings': [self.decision_card(row) for row in self.search_result.listings],
                'catalog_revision': self.search_result.projection.catalog_revision,
                'destination_resolution': {'status': 'resolved_reference'}}
        if isinstance(call, CompareCommutes):
            calls.append('commute.compare')
            observations = []
            for index, row in enumerate(rows):
                observation = deepcopy(template.observations[f'route-{index}'])
                observation['binding'].update(task_id=str(self.task_id), preference_revision=self.original.revision,
                    catalog_revision=self.search_result.projection.catalog_revision)
                observation['preference_identity'] = state_identity(self.state)
                observation['listing'] = self.decision_card(row)
                observation['reference_minutes'] = (22, 40, 61)[index]
                observation['measured_reference_route'] = True
                observation['verified_route'] = False
                observations.append(observation)
            return {'status': 'succeeded', 'route_observations': observations,
                'listings': [observation['listing'] for observation in observations],
                'coverage': {'complete': True, 'measured_ids': [str(row.listing_id) for row in rows],
                    'candidate_total': 3, 'unexamined_after_batch': 0}}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    return rows, calls, template.state.revision


@pytest.mark.parametrize('forced_timeout', [False, True])
@pytest.mark.parametrize('queued_followthrough', [False, True])
def test_served_normal_and_generation_timeout_use_same_full_portfolio_before_count(agent, monkeypatch, forced_timeout, queued_followthrough):  # noqa: F811
    repair_only_review(monkeypatch)
    class Runtime:
        def __init__(self, release):
            pass
        def generate_structured(self, **kwargs):
            agent.calls.append(kwargs)
            action = agent.actions.pop(0)
            if isinstance(action, Exception):
                raise action
            value = dict(action)
            if kwargs.get('schema_name') == 'rental_agent_answer_review':
                value.pop('action', None)
                value.pop('calls', None)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(value),
                generation=GenerationResult(content=json.dumps(value, ensure_ascii=False), model='offline-portfolio-author',
                    usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)), fallback_used=False)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)
    rows, calls, revision = install_current_portfolio(agent, monkeypatch)
    if queued_followthrough:
        with agent.factory.begin() as session:
            task = session.get(UserTask, agent.task)
            task.conversation_turn_sequence = 1
            session.add(RentalPreferenceTurn(task_id=agent.task, client_message_id='seed-existing-task',
                request_hash='0'*64, sequence=1, base_preference_revision=0, resulting_preference_revision=revision,
                user_message='预算1500，一个人住，到NUS。', assistant_reply='原有条件已保存。', patch={'operations': []},
                preference_state=task.preference_state, model='offline-seed',
                response_payload={'conversation_agent': {'final_answer_valid': True, 'context_epoch_start_turn': 0}}))
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'preferences.propose',
            'amenities_preference': '有窗最好', 'soft_fields': ['amenities_preference'],
            'evidence_clauses': {'amenities_preference': 0}}]})
    else:
        agent.actions.append({'action': 'tools', 'calls': [{'tool': 'listings.search'}]})
    if forced_timeout:
        agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    else:
        agent.actions.append({'action': 'answer', 'intent': 'preview', 'reply': '比较当前广告条件与参考行程。',
            'listing_ids': [str(rows[0].listing_id), str(rows[2].listing_id)], 'citations': ['source-1']})
    message = ('有窗最好，请继续按之前条件比较两套房源和公共交通。' if queued_followthrough else
        '按当前预算和单人条件，请先比较两套房源的房间条件和公共交通。')
    response = post(agent, message, message_id='automatic-choice', revision=revision)
    assert response.status_code == 200, response.text
    body = response.json()
    expected = [str(rows[0].listing_id), str(rows[1].listing_id)]
    assert body['conversation_agent']['final_answer_valid'], body
    assert body['advisor']['candidate_ids'] == expected, body
    assert calls == ['listings.search', 'commute.compare']
    with agent.factory() as session:
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [tool.tool_name for tool in tools] == (['preferences.propose', *calls] if queued_followthrough else calls)
        if queued_followthrough:
            followthrough = session.scalar(select(RentalWorkflowEvent.payload).where(
                RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.followthrough_search'))
            assert followthrough and followthrough['same_registered_tools_and_budget']
            assert any(value['field'] == 'amenities' and value['value'] == '有窗最好' for value in body['preference_state']['values'])
        event = session.scalar(select(RentalWorkflowEvent.payload).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.source_bound_advice'))
        assert event['automatic_selection']['selected_ids'] == expected
        assert set(event['automatic_selection']['considered_ids']) == {str(row.listing_id) for row in rows}
        assert event['outside_requested_count'] == [str(rows[2].listing_id)]
        assert not event['similar_advertisement_family_members']
        assert event['recovered_after_generation_failure'] is forced_timeout
        if forced_timeout:
            assert 'LLM.TIMEOUT' in body['conversation_agent']['errors']
        else:
            assert not body['conversation_agent']['errors']
    requests = len(agent.calls)
    replay = post(agent, message, message_id='automatic-choice', revision=revision)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert len(agent.calls) == requests and calls == ['listings.search', 'commute.compare']
    assert replay.json()['advisor']['candidate_ids'] == expected
    assert replay.json()['reply'] == body['reply']
