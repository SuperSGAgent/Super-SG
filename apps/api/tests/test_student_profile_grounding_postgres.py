"""The original accepted model payload reaches the sole writer and real question."""
from uuid import uuid4

from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_rental_task_lifecycle_v2_postgres import qualified_runtime
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.persistence.models import RentalPreferenceTurn
from api.services.conversation_tools import ConversationTools


def test_schooling_profile_does_not_repeat_rejected_optional_group_before_place_question(agent, monkeypatch):  # noqa: F811
    qualified_runtime(agent, monkeypatch)
    original = ConversationTools.execute
    calls = []
    def execute(self, call, **kwargs):
        calls.append(call.tool)
        if call.tool == 'places.lookup':
            return {'status': 'succeeded', 'query': call.query, 'resolution_status': 'unresolved',
                'resolution': {'ambiguous': True, 'candidates': [
                    {'address': 'PROVIDER FIXTURE DOVER'}, {'address': 'PROVIDER FIXTURE EAST'}]}}
        return original(self, call, **kwargs)
    monkeypatch.setattr(ConversationTools, 'execute', execute)
    message = '我在 United World College 上学，一个人租合租单间，预算1500新币，立即入住，请帮我找附近房源。'
    agent.actions.append({'task_context': proposal('请帮我找附近房源'), 'changes': {
        'school': 'United World College', 'profile': 'student', 'occupants': 1,
        'rental_mode': 'shared', 'room_privacy': 'private_room', 'budget_ceiling_sgd': 1500,
        'evidence_clauses': {'school': 0, 'profile': 0, 'occupants': 1, 'rental_mode': 1,
            'room_privacy': 1, 'budget_ceiling_sgd': 2}, 'context_clause_indices': [3]},
        'reply': 'UNVERIFIED MODEL CAMPUS MUST NOT SUPPLY THE QUESTION'})
    mid = uuid4().hex
    response = post(agent, message, message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['profile'] == 'student'
    values = {v['field']: v['value'] for v in body['preference_state']['values']}
    assert values['destination.school'] == 'United World College'
    assert values['budget.max_monthly_sgd'] == 1500 and values['household.occupants'] == 1
    assert calls == ['preferences.propose', 'places.lookup'] and len(agent.calls) == 1
    assert 'PROVIDER FIXTURE DOVER' in body['reply'] and 'UNVERIFIED MODEL' not in body['reply']
    assert 'PROFILE_REQUIRES_CURRENT_LITERAL' not in str(body['conversation_agent']['errors'])
    with agent.factory() as session:
        saved = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.workflow_run_id == body['workflow_run_id']))
        assert saved.assistant_reply == body['reply'] and saved.preference_state['profile'] == 'student'
    replay = post(agent, message, message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == 1 and len(calls) == 2
