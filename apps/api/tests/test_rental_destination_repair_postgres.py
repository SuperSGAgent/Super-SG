"""Actual owned HTTP failures, destination refinement, reload and replay."""
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_input_dependency_postgres import checkpoint, personal_intake
from test_rental_task_lifecycle_v2_postgres import install_inventory_io
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowEvent


def clarification_turn(agent, monkeypatch, *, failure='ambiguous'):  # noqa: F811
    from api.services.conversation_tools import ConversationTools
    rows, calls, _ = install_inventory_io(agent, monkeypatch)
    _, previous = personal_intake(agent, monkeypatch)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if call.tool == 'places.lookup' and call.query == 'NUS':
            if failure == 'provider':
                return {'status': 'failed', 'query': call.query, 'code': 'TEST.DESTINATION_PROVIDER_UNAVAILABLE'}
            return {'status': 'succeeded', 'query': call.query, 'resolution_status': 'unresolved',
                'resolution': {'ambiguous': failure == 'ambiguous',
                    'candidates': [{'address': '21 LOWER KENT RIDGE ROAD'}, {'address': '10 KENT RIDGE CRESCENT'}]}}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '我在NUS上学。'
    agent.actions.append({'task_context': proposal(message, 'needs'), 'changes': {'school': 'NUS'}, 'reply': ''})
    response = post(agent, message, revision=previous['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert 'TASK.DESTINATION_UNRESOLVED' in checkpoint(agent, body)['execution_blockers']
    assert not body['advisor']['candidate_ids']
    return body, rows, calls


@pytest.mark.parametrize('failure', ['ambiguous', 'not_found'])
@pytest.mark.parametrize('intermediate_budget', [False, True])
def test_actual_refinement_continues_owned_comparison_after_reload_and_replay(agent, monkeypatch, failure, intermediate_budget):  # noqa: F811
    body, rows, calls = clarification_turn(agent, monkeypatch, failure=failure)
    assert '附近车站' in body['reply'] and 'NUS' in body['reply']
    with agent.factory() as session:
        question = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        assert question.payload['schema'] == 'rental-delivered-destination-question-v3'
        assert body['reply'][slice(*question.payload['span'])] == question.payload['text']
    if intermediate_budget:
        message = '预算调整为1600。'
        agent.actions.append({'task_context': proposal(message, 'needs'),
            'changes': {'budget_ceiling_sgd': 1600}, 'reply': ''})
        response = post(agent, message, revision=body['preference_revision'])
        assert response.status_code == 200, response.text
        body = response.json()
        assert 'listings.search' not in calls
    message = '我在NUS Kent Ridge上学。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'school': 'NUS Kent Ridge'}, 'reply': ''})
    mid = uuid4().hex
    response = post(agent, message, revision=body['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    result = response.json()
    assert calls[-3:] == ['places.lookup', 'listings.search', 'commute.compare'], result
    assert set(result['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}
    assert checkpoint(agent, result)['continued_work'] == []
    before = len(calls), len(agent.calls)
    replay = post(agent, message, revision=body['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == result['reply'] and before == (len(calls), len(agent.calls))


def test_actual_provider_failure_does_not_turn_into_user_question(agent, monkeypatch):  # noqa: F811
    body, _, calls = clarification_turn(agent, monkeypatch, failure='provider')
    assert '地点解析的执行问题' in body['reply'] and '请补充' not in body['reply']
    assert 'listings.search' not in calls
    with agent.factory() as session:
        assert session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')) is None


@pytest.mark.parametrize('damage', ['requirement', 'text', 'target_fields', 'schema'])
def test_refinement_question_requires_original_observed_semantics_even_with_resigned_pointer(agent, monkeypatch, damage):  # noqa: F811
    from copy import deepcopy

    from api.services.rental_task_lifecycle import digest
    body, _, calls = clarification_turn(agent, monkeypatch)
    with agent.factory.begin() as session:
        event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
        changed = deepcopy(event.payload)
        if damage == 'requirement':
            changed['requirement']['destinations'] = [['destination.school', 'SMU']]
        elif damage == 'text':
            changed['text'] = 'arbitrary question'
        elif damage == 'target_fields':
            changed['target_fields'] = ['budget.max_monthly_sgd']
        else:
            changed['schema'] = 'rental-delivered-input-question-v2'
        event.payload = changed
        last = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        payload = deepcopy(last.payload)
        payload['state']['continued_work'][0]['question']['payload_sha256'] = digest(changed)
        last.payload = payload
    message = '我在NUS Kent Ridge上学。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'school': 'NUS Kent Ridge'}, 'reply': ''})
    response = post(agent, message, revision=body['preference_revision'])
    assert response.status_code == 200, response.text
    assert 'listings.search' not in calls
    assert not any(ref.get('activation') for ref in checkpoint(agent, response.json())['continued_work'])


def test_pause_during_refinement_saves_place_but_cannot_resume_comparison(agent, monkeypatch):  # noqa: F811
    body, _, calls = clarification_turn(agent, monkeypatch)
    message = '现在暂停新找房和新路线。我在NUS Kent Ridge上学。'
    context = proposal('我在NUS Kent Ridge上学', 'needs')
    context.update(control='pause', control_quote='现在暂停新找房和新路线')
    agent.actions.append({'task_context': context, 'changes': {'school': 'NUS Kent Ridge'}, 'reply': ''})
    response = post(agent, message, revision=body['preference_revision'])
    assert response.status_code == 200, response.text
    state = checkpoint(agent, response.json())
    assert state['search_paused'] and 'listings.search' not in calls
    assert not any(ref.get('activation') for ref in state['continued_work'])


def test_explicit_removal_answers_multiple_destination_scope_without_silent_priority(agent, monkeypatch):  # noqa: F811
    rows, calls, _ = install_inventory_io(agent, monkeypatch)
    _, previous = personal_intake(agent, monkeypatch)
    message = '我在NUS上学，在SMU工作。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'school': 'NUS', 'workplace': 'SMU'}, 'reply': ''})
    response = post(agent, message, revision=previous['preference_revision'])
    assert response.status_code == 200, response.text
    body = response.json()
    assert '保留哪个' in body['reply'] and 'listings.search' not in calls
    message = '取消我的工作地点要求。'
    agent.actions.append({'task_context': proposal(message, 'needs'),
        'changes': {'clear_fields': ['workplace']}, 'reply': ''})
    response = post(agent, message, revision=body['preference_revision'])
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result['advisor']['candidate_ids']) == {str(row.listing_id) for row in rows}, result
    assert calls[-3:] == ['places.lookup', 'listings.search', 'commute.compare']
    assert all(value['field'] != 'destination.workplace' for value in result['preference_state']['values'])
