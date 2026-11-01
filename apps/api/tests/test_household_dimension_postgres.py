"""Actual SQL admission and original failed-source recovery, never staged-only claims."""
import json

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_household_dimension_evidence import GOLD, prior_for

from api.domain.conversation_agent import UpdatePreferences
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.rental_preferences import (
    RentalPreferenceService,
    RentalPreferenceValidationError,
)


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_actual_sql_commit_revalidates_all_authored_dimensions_before_assignment(agent, case):  # noqa: F811
    state = prior_for(case)
    with agent.factory.begin() as session:
        task = session.get(UserTask, agent.task)
        task.preference_state = state.model_dump(mode='json')
        task.preference_revision = state.revision
    message = case['message']
    call = UpdatePreferences(tool='preferences.propose', operations=[{'f': 'household.occupants',
        'v': case['proposed_occupants'], 's': 'hard', 'q': message}])
    with agent.factory.begin() as session:
        service = RentalPreferenceService(session)
        args = dict(user_id=USER_ID, task_id=agent.task, client_message_id='household-sql', base_revision=0,  # noqa: C408
            message=message, digest='a'*64, patch=call.patch(0, 'household-sql', message),
            proposed_profile=None, proposed_ready=False, assistant_reply='已按原文处理人数。',
            model='offline-contract', release_id=None, fallback_used=False, agent_managed=True)
        if case['admit']:
            body = service.commit(**args)
            replay = service.commit(**args)
            assert replay['replayed'] and replay['preference_state'] == body['preference_state']
        else:
            with pytest.raises(RentalPreferenceValidationError):
                service.commit(**args)
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        turns = list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))
        if case['admit']:
            assert len(turns) == 1 and task.preference_revision == 1
            value = next(value for value in task.preference_state['values'] if value['field'] == 'household.occupants')
            assert value['value'] == case['proposed_occupants']
            assert message[slice(*value['evidence_span'])] == value['evidence_text']
        else:
            assert not turns and task.preference_state == state.model_dump(mode='json') and task.preference_revision == 0


@pytest.mark.parametrize('message,count,admit', [
    ('我有两项信息。实际入住的是妈妈。她需要正常做饭。', 2, False),
    ('实际入住的是弟弟。一个人入住。他要正常做饭。', 1, True),
])
def test_failed_source_recovery_revalidates_count_before_actual_sql_adoption(agent, monkeypatch, message, count, admit):  # noqa: F811
    repair_only_review(monkeypatch)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    failed = post(agent, message, message_id='failed-count').json()
    assert not failed['conversation_agent']['final_answer_valid']
    agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'preferences.propose',
        'recover_source_message_id': 'failed-count', 'recovery_confirmation_quote': '继续',
        'operations': [{'f': 'household.occupants', 'v': count, 's': 'hard', 'q': message}]}]},
        {'action': 'answer', 'reply': '已按原始实际人数保存。' if admit else '资料没有说明实际入住人数，请问有几个人入住？'}])
    response = post(agent, '继续', revision=failed['preference_revision'], message_id='recover-count')
    assert response.status_code == 200, response.text
    body = response.json()
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.preference_state == body['preference_state']
        values = {value['field']: value for value in task.preference_state['values']}
        if admit:
            value = values['household.occupants']
            assert value['value'] == count and value['source_message_id'] == 'failed-count'
            assert message[slice(*value['evidence_span'])] == value['evidence_text']
        else:
            assert 'household.occupants' not in values
            turns = list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))
            assert not any(op['field'] == 'household.occupants' for turn in turns for op in turn.patch.get('operations', []))
    calls = len(agent.calls)
    replay = post(agent, '继续', revision=failed['preference_revision'], message_id='recover-count')
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == calls
    assert json.loads(json.dumps(body['preference_state'])) == replay.json()['preference_state']


@pytest.mark.parametrize('ask_occupants', [True, False])
def test_serving_canonical_intake_question_persists_before_bare_reply_admission(agent, monkeypatch, ask_occupants):  # noqa: F811
    from api.domain.preferences import PreferenceField as F
    from api.domain.rental_readiness import intake_reply, rental_readiness
    from api.services.conversation_context import load_conversation_context
    from api.services.rental_preferences import RentalPreferenceService
    repair_only_review(monkeypatch)
    if ask_occupants:
        agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'preferences.propose',
            'operations': [{'f': 'budget.max_monthly_sgd', 'v': 1850, 's': 'hard', 'q': '预算1850'}]}]},
            {'action': 'answer', 'intent': 'ask', 'reply': '你打算几个人入住？我会按对应人数的房租和入住限制来比较。'}])
        first = post(agent, '预算1850', message_id='quantity-question').json()
        expected = F.HOUSEHOLD_OCCUPANTS
    else:
        question = intake_reply(rental_readiness(prior_for(GOLD['cases'][0])))
        agent.actions.append({'action': 'answer', 'intent': 'ask', 'reply': question})
        first = post(agent, '你好', message_id='quantity-question').json()
        expected = F.BUDGET_MAX_MONTHLY_SGD
    assert first['conversation_agent']['final_answer_valid'], first
    with agent.factory() as session:
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert context.preferences.consultation.last_question_fields == (expected,)
    # Consumer calls the same durable reducer independently of staged validation;
    # the serving producer's persisted question is the only bare-number authority.
    call = UpdatePreferences(tool='preferences.propose', operations=[{'f': 'household.occupants', 'v': 2, 's': 'hard', 'q': '2'}])
    with agent.factory.begin() as session:
        service = RentalPreferenceService(session)
        args = dict(user_id=USER_ID, task_id=agent.task, client_message_id='bare-follow-up',  # noqa: C408
            base_revision=first['preference_revision'], message='2', digest='b'*64,
            patch=call.patch(first['preference_revision'], 'bare-follow-up', '2'), proposed_profile=None,
            proposed_ready=False, assistant_reply='已保存实际人数。', model='offline-contract', release_id=None,
            fallback_used=False, agent_managed=True)
        if ask_occupants:
            body = service.commit(**args)
            assert service.commit(**args)['replayed']
        else:
            with pytest.raises(RentalPreferenceValidationError):
                service.commit(**args)
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        values = {value['field']: value['value'] for value in task.preference_state['values']}
        assert ('household.occupants' in values) is ask_occupants
        if ask_occupants:
            assert values['household.occupants'] == 2 and task.preference_state == body['preference_state']


def test_source_only_canonical_question_text_does_not_gain_bare_count_authority(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    agent.actions.append({'action': 'answer', 'intent': 'ask',
        'reply': '你打算几个人入住？我会按对应人数的房租和入住限制来比较。'})
    response = post(agent, '只看看现有广告，不按我的条件推荐。', message_id='source-not-question')
    assert response.status_code == 200
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.preference_state['consultation']['last_question_fields'] == []
