"""Owned source subset completion through HTTP, committed state and replay."""
from uuid import uuid4

import pytest
from rental_chat_test_support import USER_ID
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_owned_comparison_postgres import setup_displayed
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal
from test_task_rejection_v2_postgres import real_runtime

from api.domain.conversation_agent import ReadHome
from api.services.conversation_context import load_conversation_context
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('paused', [False, True])
def test_current_plural_user_source_scope_is_complete_committed_and_replay_inert(agent, monkeypatch, paused):  # noqa: F811
    rows, first = setup_displayed(agent, monkeypatch)
    real_runtime(agent, monkeypatch)
    quote = '继续把刚才广告的原来源和计价方式说清楚吧'
    message = ('保持暂停，' if paused else '') + quote + '；没展示出来或没法读取的部分请直说。'
    purpose = proposal(quote, 'source_inspection', listing_ids=[str(rows[1].listing_id)], original_text=True)
    if paused:
        purpose.update(control='pause', control_quote='保持暂停')
    agent.actions.append({'task_context': purpose, 'reply': '核对已展示的原始来源，不补写未知费用。'})
    calls, captured = [], []
    original = ConversationTools.execute

    def execute(self, call, **kwargs):
        calls.append(call)
        captured.append(self)
        assert isinstance(call, ReadHome), 'Only current disclosed source reads are authorized'
        return original(self, call, **kwargs)

    monkeypatch.setattr(ConversationTools, 'execute', execute)
    mid = uuid4().hex
    response = post(agent, message, revision=first['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'], body
    assert body['conversation_agent']['model_calls'] == 1
    assert {str(call.listing_id) for call in calls} == {str(row.listing_id) for row in rows}
    assert len(calls) == 2
    assert all(row.title in body['reply'] for row in rows), body['reply']
    assert '原文节选' in body['reply']  # Renderer discloses its bounded excerpt.
    proofs = [proof for proof in captured[-1]._source_quotation_attestations.values()
        if proof.occurrences and all(body['reply'][item.reply_start:item.reply_end] == item.text
            for item in proof.occurrences)]
    assert proofs, 'Actual delivered excerpts must retain per-occurrence source proof'
    by_id = {str(row.listing_id): row for row in rows}
    assert any({item.listing_id for item in proof.occurrences} == set(by_id) for proof in proofs)
    for proof in proofs:
        for item in proof.occurrences:
            assert item.text == getattr(by_id[item.listing_id], item.field)[item.source_start:item.source_end]
    assert body['preference_state']['values'] == first['preference_state']['values']
    events = events_for(agent, body)
    final = [event.payload['state'] for event in events if event.event_type == 'agent.rental_task_checkpoint'][-1]
    assert set(final['purpose']['goals'][0]['listing_ids']) == {str(row.listing_id) for row in rows}
    assert not final['unresolved_goal_obligations'] and final['search_paused'] is paused
    with agent.factory() as session:
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.search_paused is paused
        assert cold.preferences.values
    previous = len(agent.calls), len(calls), [event.id for event in events]
    replay = post(agent, message, revision=first['preference_revision'], message_id=mid).json()
    assert replay['replayed'] and replay['reply'] == body['reply']
    assert replay['preference_state'] == body['preference_state']
    assert (len(agent.calls), len(calls), [event.id for event in events_for(agent, body)]) == previous
