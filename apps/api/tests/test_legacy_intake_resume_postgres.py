"""Admitted legacy control survives a no-I/O intake question, with owned proof."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)

from api.domain.rental_followthrough import rental_search_control
from api.persistence.models import RentalWorkflowEvent
from api.services.conversation_context import load_conversation_context


def resume_missing_party(agent, monkeypatch):  # noqa: F811 - imported pytest fixture
    repair_only_review(monkeypatch)
    agent.actions.append({'action': 'tools', 'intent': 'update', 'calls': [{
        'tool': 'preferences.propose', 'save_only_quote': '先不找房',
        'operations': [{'f': 'budget.max_monthly_sgd', 'v': 1400, 's': 'hard', 'q': '最多1400'}]}]})
    first = post(agent, '最多1400，先不找房').json()
    agent.actions.append({'action': 'tools', 'intent': 'preview',
        'calls': [{'tool': 'listings.search'}]})
    mid = uuid4().hex
    response = post(agent, '现在开始帮我找房', revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert body['conversation_agent']['tool_calls'] == 0
    assert body['preference_state']['values'] == first['preference_state']['values']
    with agent.factory() as session:
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused
    return first, body, mid


def test_no_io_resume_retains_needs_and_replay_is_inert(agent, monkeypatch):  # noqa: F811
    first, body, mid = resume_missing_party(agent, monkeypatch)
    calls = len(agent.calls)
    with agent.factory() as session:
        before = list(session.scalars(select(RentalWorkflowEvent.id).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'])))
    replay = post(agent, '现在开始帮我找房', revision=first['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply'] and len(agent.calls) == calls
    with agent.factory() as session:
        after = list(session.scalars(select(RentalWorkflowEvent.id).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'])))
        assert before == after
        assert not load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


@pytest.mark.parametrize('damage', [
    'owner_id', 'task_id', 'run_id', 'source_message_id', 'request_hash', 'epoch',
    'span', 'admission_event_sequence', 'bare_false', 'failed_response', 'executed_admission',
    'wrong_trace_version', 'errored_response',
])
def test_invalid_legacy_mode_proof_cannot_revoke_prior_pause(agent, monkeypatch, damage):  # noqa: F811
    _, body, _ = resume_missing_party(agent, monkeypatch)
    with agent.factory.begin() as session:
        mode = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'assistance.search_mode'))
        assert mode.payload['schema'] == 'rental-legacy-intake-resume-proof-v1'
        if damage == 'bare_false':
            mode.payload = {'paused': False, 'source_message_id': mode.payload['source_message_id']}
        elif damage in {'failed_response', 'wrong_trace_version', 'errored_response'}:
            from api.persistence.models import RentalPreferenceTurn
            turn = session.scalar(select(RentalPreferenceTurn).where(
                RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
            changed = {'failed_response': {'final_answer_valid': False},
                'wrong_trace_version': {'version': 'rental-task-context-v2'},
                'errored_response': {'errors': ['TOOL_FAILED']}}[damage]
            turn.response_payload = {**turn.response_payload, 'conversation_agent': {
                **turn.response_payload['conversation_agent'], **changed}}
        elif damage == 'executed_admission':
            admission = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == body['workflow_run_id'],
                RentalWorkflowEvent.event_type == 'agent.intake_required'))
            admission.payload = {**admission.payload, 'tool_executed': True}
        else:
            wrong = {'epoch': 99, 'span': [0, 1], 'admission_event_sequence': 99999}.get(damage, 'foreign')
            mode.payload = {**mode.payload, damage: wrong}
    with agent.factory() as session:
        assert load_conversation_context(session, user_id=USER_ID, task_id=agent.task).search_paused


@pytest.mark.parametrize('message', [
    '先取消入住日期要求，先不找房', '取消通勤要求，暂停搜索',
    '先移除做饭要求，先不要找房', '先修改预算要求，先不要继续找房',
    '先保存通勤要求，暂停搜索', '先取消入住日期要求，而且不要新增广告搜索或路线计算',
])
def test_nominal_requirement_object_does_not_report_the_following_stop(message):
    assert rental_search_control(message) == 'pause'


@pytest.mark.parametrize('message', [
    '不要现在开始帮我找房', '别目前恢复找房', '不打算现在开始找房',
    'do not now resume searching', 'do not currently start searching',
])
def test_negation_governs_temporally_modified_resume(message):
    from api.domain.rental_followthrough import valid_resume_quote
    assert not valid_resume_quote(message, message)
