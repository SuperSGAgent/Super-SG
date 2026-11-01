"""Leased persistence protocol; actual canonical producer has separate pure tests."""
import hashlib

import pytest
import test_conversation_agent_postgres as base
from sqlalchemy import select

from api.domain.rental_progressive import MaterialQuestion
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
from api.services import rental_advice_delivery
from api.services.rental_decision_rationale import QuestionOccurrence


@pytest.fixture(scope='module')
def postgres_engine():
    yield from base.postgres_engine.__wrapped__()


@pytest.fixture
def agent(postgres_engine, monkeypatch):
    return base.agent.__wrapped__(postgres_engine, monkeypatch)


QUESTION = MaterialQuestion(topic='commute_reference_range', text='你能接受怎样的参考通勤范围？',
    signature='synthetic-exact-question-proof', candidate_ids=(), source_references=())
REPLY = '已说明当前比较依据。' + QUESTION.text


def events(agent):
    with agent.factory() as session:
        return list(session.scalars(select(RentalWorkflowEvent).join(RentalWorkflowRun,
            RentalWorkflowRun.id == RentalWorkflowEvent.run_id).where(
            RentalWorkflowRun.task_id == agent.task,
            RentalWorkflowEvent.event_type == 'agent.rental_progressive_question')))


@pytest.mark.parametrize('correct_hash', [True, False])
def test_composed_question_persists_only_with_whole_final_reply_proof(agent, monkeypatch, correct_hash):
    def occurrence(answer, tools):
        if QUESTION.signature in tools.progressive_question_history:
            return None
        return QuestionOccurrence(question=QUESTION, reply_start=len('已说明当前比较依据。'),
            reply_end=len(REPLY), final_reply_sha256=hashlib.sha256(
                (REPLY if correct_hash else REPLY + 'not-delivered').encode()).hexdigest())
    monkeypatch.setattr(rental_advice_delivery, 'source_advice_question_occurrence', occurrence)
    agent.actions.append({'action': 'answer', 'reply': REPLY})
    first = base.post(agent, '请说明比较依据。')
    assert first.status_code == 200, first.text
    recorded = events(agent)
    assert len(recorded) == int(correct_hash)
    if correct_hash:
        assert recorded[0].payload['signature'] == QUESTION.signature
        def next_occurrence(answer, tools):
            assert QUESTION.signature in tools.progressive_question_history
        monkeypatch.setattr(rental_advice_delivery, 'source_advice_question_occurrence', next_occurrence)
        agent.actions.append({'action': 'answer', 'reply': '已保留之前的问题，不会重复提问。'})
        second = base.post(agent, '知道了', revision=first.json()['preference_revision'])
        assert second.status_code == 200, second.text
        assert len(events(agent)) == 1


def test_removed_question_from_failed_author_is_not_persisted(agent, monkeypatch):
    def unexpected(*args):
        raise AssertionError('Fallback text cannot acquire a delivered canonical question')
    monkeypatch.setattr(rental_advice_delivery, 'source_advice_question_occurrence', unexpected)
    agent.actions.extend([LLMRuntimeError(LLMErrorCode.TIMEOUT), LLMRuntimeError(LLMErrorCode.TIMEOUT)])
    response = base.post(agent, '请说明比较依据。')
    assert response.status_code == 200, response.text
    assert response.json()['fallback_used'] and not events(agent)
