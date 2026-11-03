"""Controlled first-source follow-up, not a replay of an absent model proposal."""
import json
from copy import deepcopy
from uuid import uuid4

from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_owned_universal_choice_projection_postgres import (
    test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay as initial_turn,
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.rental_user_choices import project_user_choices
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.routes import rental_chat
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context

MESSAGE = '现在先只看你上一条实际展示的第一套广告，其他房子先不讨论，也不要重新搜索。它的报价到底是整间房给两个人住的月租，还是单人价或床位价？广告没有说清楚的就直接告诉我没说清楚；不要把还没确定的夫妻入住条件说成已经接受。'


def test_complete_original_followup_keeps_notes_and_cold_source_scope_without_new_discovery(agent, monkeypatch):  # noqa: F811
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        body = prior.response_payload
        first_id = body['advisor']['candidate_ids'][0]
        original_notes = body['conversation_agent']['notes']
        original_state = body['preference_state']
    # The scripted search read view must honor the actual first owned selector,
    # not return a second source when a detail read has a narrowed ID set.
    search = conversation_tools.search_listings
    def detail_only(session, request, **kwargs):
        ids = kwargs.get('only_listing_ids')
        assert ids is not None, 'Source-only original follow-up cannot discover new listings'
        result = search(session, request, **kwargs)
        rows = tuple(r for r in result.listings if r.listing_id in ids)
        assert tuple(str(r.listing_id) for r in rows) == (first_id,)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', detail_only)
    runtime = rental_chat.AgentRuntime
    actual_messages = []
    class CapturingRuntime:
        def __init__(self, release):
            self.delegate = runtime(release)
        def generate_structured(self, **kwargs):
            actual_messages.append(deepcopy(kwargs['messages']))
            return self.delegate.generate_structured(**kwargs)
    monkeypatch.setattr(rental_chat, 'AgentRuntime', CapturingRuntime)
    # C15 original failed before ANY model; this is a controlled legal proposal,
    # never represented as the original upstream model's unavailable output.
    agent.actions.append({'reply': '', 'task_context': proposal(
        '现在先只看你上一条实际展示的第一套广告', 'source_inspection',
        listing_ids=[first_id], original_text=True)})
    mid = uuid4().hex
    before = len(agent.calls)
    response = post(agent, MESSAGE, revision=original_state['revision'], message_id=mid)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['conversation_agent']['final_answer_valid'], result
    assert len(agent.calls) == before + 1
    assert 'TASK.MODEL_INPUT_BUDGET_EXHAUSTED' not in result['conversation_agent']['errors']
    events = events_for(agent, result)
    admission = next(e.payload for e in events if e.event_type == 'agent.model_input_admitted')
    assert admission['total_planned_bound'] <= 40000 and admission['local_output_planning_bound'] == 800
    assert actual_messages[0][-1] == {'role': 'user', 'content': MESSAGE}
    packet = json.loads(actual_messages[0][0]['content'])
    assert packet['unverified_user_notes']['authority'] == 'unverified_user_context_not_property_fact'
    assert packet['unverified_user_notes']['items'] == original_notes
    assert result['conversation_agent']['notes'] == original_notes
    assert result['advisor']['candidate_ids'] == [first_id]
    assert '1200' in result['reply'] and 'No smoking' in result['reply']
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert [n.model_dump(mode='json') for n in cold.notes] == original_notes
        saved = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == result['workflow_run_id']))
        assert saved.user_message == MESSAGE and saved.assistant_reply == result['reply']
        tools = list(session.scalars(select(RentalWorkflowToolRun).where(RentalWorkflowToolRun.run_id == result['workflow_run_id'])))
        assert [t.tool_name for t in tools] == ['listings.detail']
        reports = tuple(session.scalars(select(RentalPreferenceTurn.user_message).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence)))
        assert next(f.value for f in project_user_choices(reports) if f.topic == 'smoking') == 'no_smoking'
    after = len(agent.calls), [e.id for e in events]
    replay = post(agent, MESSAGE, revision=original_state['revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == result['reply'] and replay.json()['conversation_agent']['notes'] == original_notes
    assert after == (len(agent.calls), [e.id for e in events_for(agent, result)])


def test_full_note_id_is_addressable_for_actual_withdrawal_cold_and_replay(agent, monkeypatch):  # noqa: F811
    test_complete_original_followup_keeps_notes_and_cold_source_scope_without_new_discovery(agent, monkeypatch)
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(
            RentalPreferenceTurn.task_id == agent.task).order_by(RentalPreferenceTurn.sequence.desc()))
        before = prior.response_payload
        target = next(n for n in before['conversation_agent']['notes'] if n['quote'] == '下个月搬入')
        initial = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task,
            RentalPreferenceTurn.sequence == 1))
        initial_payload = deepcopy(initial.response_payload)
    message = '请撤回下个月搬入这条备注，其他已保存条件保留；本轮只保存。'
    agent.actions.append({'reply': '已撤回该备注，其余条件保留。', 'changes': {
        'withdraw_context_ids': [target['id']]}, 'task_context': proposal('其他已保存条件保留', 'needs')})
    mid = uuid4().hex
    count = len(agent.calls)
    response = post(agent, message, revision=before['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert len(agent.calls) == count + 1
    current_notes = body['conversation_agent']['notes']
    expected = [dict(n, status='withdrawn') if n['id'] == target['id'] else n
                for n in before['conversation_agent']['notes']]
    assert current_notes == expected
    assert body['preference_state']['values'] == before['preference_state']['values']
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert [n.model_dump(mode='json') for n in cold.notes] == expected
        assert session.get(RentalPreferenceTurn, initial.id).response_payload == initial_payload
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [t.tool_name for t in rows] == ['preferences.propose']
        # Existing tool-result contract lists active notes only; immutable
        # response/cold history above retains the withdrawn note and its ID.
        assert target['id'] not in {n['id'] for n in rows[0].result['notes']}
    visible = next(e.payload['visible_arguments'] for e in events_for(agent, body)
        if e.event_type == 'agent.task_visible_proposal')
    assert visible['changes']['withdraw_context_ids'] == [target['id']]
    count = len(agent.calls)
    replay = post(agent, message, revision=before['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['conversation_agent']['notes'] == expected and len(agent.calls) == count
