"""Actual source/contact reply retains one canonical question and raw-source authority."""
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import (
    install_inventory_io,
    qualified_runtime,
)
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalWorkflowEvent
from api.services.conversation_tools import ConversationTools


def test_actual_source_contact_delivery_retains_single_question_before_contact_suffix(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    rows, calls, _ = install_inventory_io(agent, monkeypatch)
    original = ConversationTools.execute
    def execute(self, call, **kwargs):
        if call.tool == 'listings.detail':
            calls.append(call.tool)
            row = next(row for row in rows if row.listing_id == call.listing_id)
            return {'status': 'succeeded', 'listing': self.card(row, detail=True)}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '请先给两条原始广告线索，再准备三个联系前问题。'
    context = proposal('请先给两条原始广告线索', 'source_browse', display_count=2)
    context['goals'] += proposal('准备三个联系前问题', 'contact_preparation')['goals']
    agent.actions.append({'task_context': context, 'reply': ''})
    response = post(agent, message)
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == ['listings.search', 'listings.detail', 'listings.detail'], body
    assert '不是适合你的推荐' in body['reply'] and '每月总费用' in body['reply']
    from test_rental_input_dependency_postgres import record_private
    record_private(agent, body)
    from api.domain.preferences import PreferenceState
    from api.domain.rental_readiness import intake_reply, rental_input_assessment
    text = intake_reply(rental_input_assessment(PreferenceState()))
    assert body['reply'].count(text) == 1
    assert body['reply'].index(text) < body['reply'].index('每月总费用')
    with agent.factory() as session:
        checkpoint = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'],
            RentalWorkflowEvent.event_type == 'agent.rental_task_checkpoint')
            .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
        state = checkpoint.payload['state']
        assert state['continued_work'] == []  # Completed browsing cannot revive via later core input.
        assert {goal['kind'] for goal in state['purpose']['goals']} == {'source_browse', 'contact_preparation'}
        assert all(item['status'] == 'delivered' for item in state['completion'])
