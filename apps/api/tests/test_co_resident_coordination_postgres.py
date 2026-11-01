"""Actual SQL admission of coordinated resident cardinality, plus typed serving replay."""
import pytest
from rental_chat_test_support import USER_ID
from test_co_resident_coordination import GOLD
from test_conversation_agent_postgres import (  # noqa: F401
    agent,
    post,
    postgres_engine,
    repair_only_review,
)
from test_household_dimension_postgres import (
    test_actual_sql_commit_revalidates_all_authored_dimensions_before_assignment as check_sql,
)
from test_rental_natural_arguments_postgres import typed_runtime

from api.persistence.models import UserTask


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_independent_co_resident_cardinality_is_revalidated_at_durable_sql_boundary(agent, case):  # noqa: F811
    check_sql(agent, case)


def test_explicit_residence_partner_pair_flows_through_typed_serving_and_replay(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    typed_runtime(agent, monkeypatch)
    message = 'I am moving with my partner'
    agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'occupants': 2}]},
        {'action': 'answer', 'intent': 'ask', 'reply': 'What monthly rental budget should I use? A rough range is fine.'}])
    response = post(agent, message, message_id='resident-partner')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and not body['conversation_agent']['errors'], body
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.user_id == USER_ID and task.preference_state == body['preference_state']
        value = next(value for value in task.preference_state['values'] if value['field'] == 'household.occupants')
        assert value['value'] == 2 and value['evidence_text'] == message
        assert value['source_message_id'] == 'resident-partner' and message[slice(*value['evidence_span'])] == message
    count = len(agent.calls)
    replay = post(agent, message, message_id='resident-partner')
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == count
    assert replay.json()['preference_state'] == body['preference_state']
