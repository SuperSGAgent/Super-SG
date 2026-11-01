"""Captured first-submit arguments through active typed adapter and owned commit."""
import json
from types import SimpleNamespace

from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_rental_intake_protocol_postgres import install_read_only_fakes
from test_rental_natural_argument_contract import GOLD

from api.domain.cooking_need import effective_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_user_choices import project_user_choices
from api.llm.contracts import GenerationResult, GenerationUsage
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowEvent, UserTask
from api.routes import rental_chat
from api.services.conversation_context import load_conversation_context


def typed_runtime(harness, monkeypatch):
    """Supply raw captured bytes to the SAME response model as the active adapter."""
    class Runtime:
        def __init__(self, release):
            pass

        def generate_structured(self, **kwargs):
            harness.calls.append(kwargs)
            action = harness.actions.pop(0)
            return SimpleNamespace(value=kwargs['response_model'].model_validate(action),
                generation=GenerationResult(content=json.dumps(action, ensure_ascii=False), model='captured-not-live',
                    usage=GenerationUsage(input_tokens=100, output_tokens=100, total_tokens=200)), fallback_used=False)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', Runtime)


def test_actual_first_rejected_intro_and_habits_commit_with_owned_provenance(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    calls = install_read_only_fakes(monkeypatch)
    typed_runtime(agent, monkeypatch)
    agent.actions.extend([GOLD['intro']['proposal'], {'action':'answer','intent':'ask','reply':'你每月租金预算上限是多少新币？'}])
    first = post(agent, GOLD['intro']['message'], message_id='captured-intro')
    assert first.status_code == 200, first.text
    intro = first.json()
    assert intro['conversation_agent']['final_answer_valid']
    assert intro['preference_state']['profile'] == 'student'
    assert {v['field']:v['value'] for v in intro['preference_state']['values']} == {
        'destination.school':'NUS','rental_mode':'shared'}
    agent.actions.extend([GOLD['habits']['proposal'], {'action':'answer','intent':'ask','reply':'需要小煮、无屋主同住的条件已记下；你的每月预算上限是多少？'}])
    response = post(agent, GOLD['habits']['message'], revision=intro['preference_revision'], message_id='captured-habits')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid']
    assert not body['conversation_agent']['errors']
    values = {v['field']:v for v in body['preference_state']['values']}
    assert {k:v['value'] for k,v in values.items()} == {'destination.school':'NUS','rental_mode':'shared',
        'household.occupants':1,'household.pets':'none','policy.visitors':'not_required',
        'cooking.required':True,'landlord_resident.accepted':False}
    assert effective_cooking_minimum(PreferenceState.model_validate(body['preference_state'])) == 'light'
    messages = {'captured-intro':GOLD['intro']['message'], 'captured-habits':GOLD['habits']['message']}
    for value in values.values():
        assert messages[value['source_message_id']][slice(*value['evidence_span'])] == value['evidence_text']
    assert values['cooking.required']['evidence_text'] == '平时需要小煮'
    assert {n['quote'] for n in body['conversation_agent']['notes']} == {'男生','不抽烟'}
    assert calls.count('preferences.propose') == 2
    with agent.factory() as session:
        assert session.get(UserTask, agent.task).preference_state == body['preference_state']
        turns = list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))
        assert len(turns) == 2
        assert {t.user_message for t in turns} == set(messages.values())
        context = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert {n.quote for n in context.notes} == {'男生','不抽烟'}
        reports = tuple(m['content'] for m in context.recent_dialogue if m['role'] == 'user')
        facts = {f.topic:f for f in project_user_choices(reports)}
        assert facts['occupant_gender'].value == 'male'
        assert facts['smoking'].value == 'no_smoking'
        assert facts['cooking'].value == 'light'
        assert context.pending_input is None
        assert not session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.requirement_update_unapplied'))
    count = len(agent.calls)
    replay = post(agent, GOLD['habits']['message'], revision=intro['preference_revision'], message_id='captured-habits')
    assert replay.json()['replayed'] and len(agent.calls) == count
