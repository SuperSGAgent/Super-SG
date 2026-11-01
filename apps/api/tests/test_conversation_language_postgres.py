"""Owned committed dialogue drives both planner and final author language."""
import json
from uuid import uuid4

import pytest
import test_conversation_agent_postgres as base

from api.domain.preferences import PreferenceState
from api.persistence.models import RentalPreferenceTurn, UserTask


@pytest.fixture(scope="module")
def postgres_engine():
    yield from base.postgres_engine.__wrapped__()


@pytest.fixture
def agent(postgres_engine, monkeypatch):
    return base.agent.__wrapped__(postgres_engine, monkeypatch)


def turn(agent, message, revision, expected):
    start = len(agent.calls)
    agent.actions.append({"action": "answer", "reply": "已收到。" if expected == "Chinese" else "Understood."})
    response = base.post(agent, message, revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    calls = agent.calls[start:]
    assert any(c['schema_name'] == 'rental_agent_answer_review' for c in calls)
    for call in calls:
        packet = json.loads(call['messages'][0]['content'])
        assert packet['response_language'] == expected
    return body['preference_revision']


def test_retained_chinese_numeric_correction_and_explicit_switch(agent):
    revision = 0
    for message in ['我是 NUS 学生，想找合租', '500', 'sorry， 是1500', '一个人']:
        revision = turn(agent, message, revision, 'Chinese')
    revision = turn(agent, '可以用英文回复', revision, 'English')
    turn(agent, '1500', revision, 'English')


def test_english_numeric_and_entities_do_not_borrow_foreign_task_language(agent):
    foreign = uuid4()
    with agent.factory.begin() as session:
        session.add(UserTask(id=foreign, user_id='different-owner', task_type='find_home', status='active',
            title='foreign language', state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode='json'), preference_revision=0,
            conversation_turn_sequence=1))
        session.flush()
        session.add(RentalPreferenceTurn(task_id=foreign, client_message_id='foreign-message',
            sequence=1, user_message='请用中文回答', assistant_reply='中文',
            request_hash='foreign-hash', preference_state=PreferenceState().model_dump(mode='json'),
            base_preference_revision=0, resulting_preference_revision=0, patch={}, model='fixture',
            response_payload={}))
    revision = turn(agent, 'I need a room near NUS', 0, 'English')
    revision = turn(agent, '500', revision, 'English')
    turn(agent, 'Clementi', revision, 'English')


def test_new_task_and_reset_epoch_do_not_inherit_old_language(agent):
    revision = turn(agent, '我是 NUS 学生，想找合租', 0, 'Chinese')
    agent.actions.extend([
        {'action': 'tools', 'calls': [{'tool': 'preferences.propose',
            'reset_search': True, 'reset_quote': 'Start over'}]},
        {'action': 'answer', 'reply': 'Starting a new search.'},
    ])
    response = base.post(agent, 'Start over', revision)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['context_epoch_start_turn'] == 2
    turn(agent, '500', body['preference_revision'], 'English')
    agent.task = uuid4()
    with agent.factory.begin() as session:
        session.add(UserTask(id=agent.task, user_id='malformed-fallback-user', task_type='find_home', status='active',
            title='new task', state={}, revision=1,
            preference_state=PreferenceState().model_dump(mode='json'), preference_revision=0,
            conversation_turn_sequence=0))
    turn(agent, '1500', 0, 'English')


def test_language_established_before_clipped_prompt_history_survives(agent):
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.conversation_turn_sequence = 14
        for sequence in range(1, 15):
            session.add(RentalPreferenceTurn(task_id=agent.task,
                client_message_id=f'history-{sequence}', request_hash='history-hash',
                sequence=sequence, base_preference_revision=0, resulting_preference_revision=0,
                user_message='我是 NUS 学生，想找合租' if sequence == 1 else '500',
                assistant_reply='Recorded.', patch={},
                preference_state=PreferenceState().model_dump(mode='json'),
                response_payload={}, model='fixture'))
    turn(agent, '1500', 0, 'Chinese')
