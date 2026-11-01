"""Current control scope must survive projection and persistence, not just parse."""
import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401
from test_rental_decision_rationale import tools_for_priority

from api.persistence.models import RentalWorkflowEvent, UserTask
from api.services.conversation_context import load_conversation_context


@pytest.mark.parametrize('message', [
    '现在只暂停。', '先只暂停。', '暂时就暂停。', '目前先暂停。',
    '只暂停，不更改条件。', '如果将来我想看未推荐的，再说；现在只暂停。',
])
def test_current_pause_with_compositional_modifiers_is_durable_and_replay_inert(agent, message):  # noqa: F811
    prior, _, _ = tools_for_priority()
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = prior.state.model_dump(mode='json')
    before_values = prior.state.model_dump(mode='json')['values']
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    agent.actions.append({'action': 'answer', 'intent': 'ask', 'reply': '好的，找房已暂停，条件不变。'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert response.status_code == 200
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert not body['conversation_agent']['errors'], body
    assert body['conversation_agent']['tool_calls'] == 0
    assert sorted(body['preference_state']['values'], key=lambda value: value['field']) == sorted(before_values, key=lambda value: value['field'])
    calls = deepcopy(agent.calls)
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
        modes = list(session.scalars(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'assistance.search_mode')))
        assert modes and all(mode.payload['paused'] is True for mode in modes)
    replay = post(agent, message, message_id=mid, revision=prior.state.revision)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and agent.calls == calls
    if prefix := os.getenv('CONTROL_MODIFIER_PROOF_PATH'):
        out = Path(prefix + '-' + hashlib.sha256(message.encode()).hexdigest()[:12] + '.private.json')
        assert not out.exists()
        out.write_text(json.dumps({'input': message, 'status': response.status_code,
            'response': body, 'replayed': replay.json(), 'persisted_mode_events': [event.payload for event in modes],
            'reloaded_search_paused': True, 'accepted_values_unchanged_by_field': True,
            'replay_added_model_calls': False}, ensure_ascii=False, indent=2))
        out.chmod(0o600)
