"""Native entry keeps mixed-facility polarity and actual accepted strength."""
import pytest
from sqlalchemy import select
from test_amenity_value_grounding_postgres import native_author
from test_conversation_agent_postgres import agent, post, postgres_engine  # noqa: F401

from api.domain.preferences import PreferenceState
from api.persistence.models import RentalWorkflowEvent, UserTask


@pytest.mark.parametrize('message,soft,accepted', [
    ('不要求独卫但有窗最好', True, True),
    ('no need for a private bathroom but prefer a window', True, True),
    ('独卫必须有，但有窗更好', True, True),
    ('不要求独卫但必须有窗', False, True),
    ('不要求独卫但必须有窗', True, False),
    ('不要求独卫但有窗最好', False, False),
    ('The ad says no need for a private bathroom but prefer a window', True, False),
])
def test_native_actual_mixed_facility_save_strength_and_replay(agent, monkeypatch, message, soft, accepted):  # noqa: F811
    native_author(agent, monkeypatch)
    arguments = {'amenities_preference': '有窗'}
    if soft:
        arguments['soft_fields'] = ['amenities_preference']
    agent.actions.extend([
        {'action':'tools','calls':[{'tool':'preferences.propose', **arguments}]},
        {'action':'answer','reply':'按你的原话处理，其他条件保持不变。'},
    ])
    response = post(agent, message, message_id='native-amenity-local-scope')
    assert response.status_code == 200, response.text
    body = response.json()
    with agent.factory() as session:
        started = session.scalar(select(RentalWorkflowEvent.payload).where(
            RentalWorkflowEvent.run_id == body['workflow_run_id'], RentalWorkflowEvent.event_type == 'agent.started'))
        assert started['protocol'] == 'native_tools'
        state = PreferenceState.model_validate(session.get(UserTask, agent.task).preference_state)
        saved = next((v for v in state.values if v.field == 'amenities'), None)
        assert bool(saved) is accepted, body
        if saved:
            assert saved.value == '有窗'
            assert saved.strength == ('soft' if soft else 'hard')
            assert saved.evidence_text == message
            assert message[slice(*saved.evidence_span)] == message
    calls = len(agent.calls)
    replay = post(agent, message, message_id='native-amenity-local-scope')
    assert replay.json()['replayed'] and replay.json()['reply'] == body['reply']
    assert len(agent.calls) == calls
