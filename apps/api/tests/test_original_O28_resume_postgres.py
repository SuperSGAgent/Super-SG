"""Original current discovery resume survives an unrelated unbound source goal."""
import json
from copy import deepcopy
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    actual_responses,
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_O28_repair_contract import original
from test_rental_task_lifecycle_v2_postgres import (
    events_for,
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowToolRun
from api.services.conversation_context import load_conversation_context


def seed_paused(agent):  # noqa: F811 - imported pytest fixture
    message = '一个人住，预算最多1450，在NUS上学。请保存条件。先暂停搜索。'
    context = proposal('请保存条件', 'needs')
    context.update(control='pause', control_quote='先暂停搜索')
    agent.actions.append({'task_context': context,
        'changes': {'occupants': 1, 'budget_ceiling_sgd': 1450, 'school': 'NUS'}, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused
        assert next(v.value for v in cold.preferences.values if v.field.value == 'budget.max_monthly_sgd') == 1450
    return body


def check_cold_and_replay(agent, message, mid, first, body, calls, *, paused):  # noqa: F811
    events = events_for(agent, body)
    checkpoints = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint']
    assert checkpoints and checkpoints[-1]['search_paused'] is paused
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused is paused
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
        # A new committed turn/preview may advance revision and consultation;
        # canonical saved requirements themselves must remain unchanged.
        assert body['preference_state']['values'] == first['preference_state']['values']
        assert body['preference_state']['profile'] == first['preference_state']['profile']
        assert body['preference_state']['pending_clarifications'] == first['preference_state']['pending_clarifications']
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert all(row.status == 'succeeded' for row in tools)
        assert all(row.tool_name not in {'listings.detail', 'commute.compare'} for row in tools)
    before = deepcopy((len(agent.calls), calls, [e.id for e in events]))
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert replay.json()['preference_state'] == body['preference_state']
    assert (len(agent.calls), calls, [e.id for e in events_for(agent, body)]) == before
    return checkpoints[-1], tools


@pytest.mark.parametrize('transport', ['native', 'responses'])
def test_original_resume_searches_without_reading_unbound_comparison(agent, monkeypatch, transport):  # noqa: F811
    if transport == 'responses':
        packets = actual_responses(agent, monkeypatch)
    else:
        qualified_runtime(agent, monkeypatch, native=True)
        packets = None
    _, calls, measured = install_inventory_io(agent, monkeypatch)
    first = seed_paused(agent)
    before = len(calls), len(agent.calls)
    record = original('O1', 3)
    agent.actions.append(deepcopy(record['proposals'][0]))
    mid = uuid4().hex
    response = post(agent, record['message'], revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(agent.calls) == before[1] + 1, body
    assert calls[before[0]:] == ['places.lookup', 'listings.search'], body
    assert not measured, 'Route restriction must survive global discovery resumption'
    final, tools = check_cold_and_replay(agent, record['message'], mid, first, body, calls, paused=False)
    assert final['purpose']['control'] == 'resume'
    assert [goal['kind'] for goal in final['purpose']['goals']] == ['personal_comparison']
    assert len(final['unresolved_goal_obligations']) == 1
    pending = final['unresolved_goal_obligations'][0]
    assert pending['goal']['kind'] == 'owned_comparison' and pending['goal']['listing_ids'] == []
    assert pending['missing'] == ['TASK.SOURCE_SCOPE_NOT_BOUND']
    search = next(row for row in tools if row.tool_name == 'listings.search')
    assert 'owned_comparison' not in json.dumps(search.parameters)
    assert 'listing_ids' not in search.parameters
    if packets is not None:
        assert json.loads(packets[-1])['input'][-1] == {'role': 'user', 'content': record['message']}


@pytest.mark.parametrize('negative', ['source_only', 'no_resume', 'current_stop'])
def test_unbound_sources_or_missing_or_conflicting_control_do_not_unpause(agent, monkeypatch, negative):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    _, calls, measured = install_inventory_io(agent, monkeypatch)
    first = seed_paused(agent)
    before = len(calls)
    record = original('O1', 3)
    message = record['message']
    value = deepcopy(record['proposals'][0])
    if negative == 'source_only':
        value['task_context']['goals'] = value['task_context']['goals'][1:]
    elif negative == 'no_resume':
        value['task_context'].update(control='unchanged')
        del value['task_context']['control_quote']
    else:
        message = '先暂停搜索。' + message
    # Repeated scripted proposals are not actual retries by this test; they allow
    # the normal bounded rejection loop to terminate without mock queue failure.
    agent.actions.extend(deepcopy(value) for _ in range(4))
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls[before:] == [] and not measured, body
    check_cold_and_replay(agent, message, mid, first, body, calls, paused=True)
