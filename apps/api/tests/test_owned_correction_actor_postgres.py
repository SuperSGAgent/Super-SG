"""Frozen original rejected actor payload → paused durable save and replay."""
import json
import os
from pathlib import Path

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_decision_pipeline import room
from test_rental_natural_arguments_postgres import typed_runtime

from api.domain.cooking_need import effective_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_decision import decision_evidence
from api.domain.rental_user_choices import project_user_choices
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowToolRun,
    UserTask,
)
from api.services.conversation_context import load_conversation_context

GOLD = json.loads((Path(__file__).parent / 'fixtures/owned_correction_actor_first_submit.json').read_text())


@pytest.mark.parametrize('attempt', [0, 1])
def test_original_correction_header_payload_saves_actual_renter_and_full_owned_evidence(agent, monkeypatch, attempt):  # noqa: F811
    repair_only_review(monkeypatch)
    prior = PreferenceState.model_validate(GOLD['previous_response']['preference_state'])
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior.model_dump(mode='json')
        task.preference_revision = prior.revision
        task.conversation_turn_sequence = 1
        session.add(RentalPreferenceTurn(task_id=agent.task,
            client_message_id=prior.values[0].source_message_id, request_hash='0' * 64, sequence=1,
            base_preference_revision=0, resulting_preference_revision=prior.revision,
            user_message=GOLD['previous_message'], assistant_reply='原有双人需求已保留。',
            patch={'operations': []}, preference_state=prior.model_dump(mode='json'), model='captured-fixture',
            response_payload={'conversation_agent': {'notes': GOLD['previous_response']['notes'],
                'final_answer_valid': True, 'context_epoch_start_turn': 0}}))
    typed_runtime(agent, monkeypatch)
    agent.actions.extend([GOLD['proposals'][attempt],
        {'action': 'answer', 'intent': 'update', 'reply': '本轮只保存实际入住者及做饭更正，找房保持暂停。'}])
    response = post(agent, GOLD['message'], message_id='owned-correction', revision=prior.revision)
    assert response.status_code == 200
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and not body['conversation_agent']['errors'], body
    assert body['conversation_agent']['tool_calls'] == 1
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.search_paused and context.pending_input is None
        task = session.get(UserTask, agent.task)
        assert task.preference_state == body['preference_state']
        state = PreferenceState.model_validate_json(json.dumps(task.preference_state))
        assert effective_cooking_minimum(state) == 'normal'
        values = {value.field.value: value for value in state.values}
        assert values['household.occupants'].value == 1
        assert values['cooking.required'].value is True
        assert values['landlord_resident.accepted'].value is False
        for field in ('budget.max_monthly_sgd', 'destination.school', 'commute.max_minutes'):
            assert values[field].model_dump() == next(value for value in prior.values if value.field.value == field).model_dump()
        raw = values['cooking.required'].evidence_text
        assert raw.startswith('先保存这个更正：实际入住的是弟弟')
        assert raw.endswith('他要正常做饭')
        assert GOLD['message'][slice(*values['cooking.required'].evidence_span)] == raw
        reports = tuple(message['content'] for message in context.recent_dialogue if message['role'] == 'user')
        facts = {fact.topic: fact for fact in project_user_choices(reports)}
        assert facts['occupant_gender'].value == 'male' and facts['cooking'].value == 'normal'
        assert facts['cooking'].quote == raw
        assert decision_evidence(room(description='只能小煮，不可炒菜'), state, reports=reports).automatic_route == 'excluded_known_conflict'
        assert decision_evidence(room(description='允许正常做饭，无屋主同住'), state, reports=reports).automatic_route == 'eligible_for_measurement'
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [tool.tool_name for tool in tools] == ['preferences.propose']
        modes = list(session.scalars(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'assistance.search_mode')))
        assert modes and all(mode.payload['paused'] is True for mode in modes)
    count = len(agent.calls)
    replay = post(agent, GOLD['message'], message_id='owned-correction', revision=prior.revision)
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == count
    assert replay.json()['reply'] == body['reply']
    if prefix := os.getenv('OWNED_CORRECTION_PROOF_PATH'):
        out = Path(prefix + f'-{attempt}.private.json')
        assert not out.exists()
        out.write_text(json.dumps({'source_result_sha256': GOLD['source_result_sha256'], 'input': GOLD['message'],
            'response': body, 'replay': replay.json(), 'reloaded_state': state.model_dump(mode='json'),
            'renter_cooking_facts': {key: value.model_dump(mode='json') for key, value in facts.items()},
            'search_paused': context.search_paused, 'actual_tools': [tool.tool_name for tool in tools]}, ensure_ascii=False, indent=2))
        out.chmod(0o600)
