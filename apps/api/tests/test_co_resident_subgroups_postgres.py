"""Actual SQL people-subgroup totals, with serving save and inert replay."""
import pytest
from test_co_resident_subgroups import GOLD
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
def test_subgroup_count_is_not_promoted_at_actual_sql_boundary(agent, case):  # noqa: F811
    check_sql(agent, case)


def test_self_plus_two_people_saves_three_through_actual_typed_serving(agent, monkeypatch):  # noqa: F811
    repair_only_review(monkeypatch)
    typed_runtime(agent, monkeypatch)
    message = '我和两个人一起入住。'
    agent.actions.extend([{'action': 'tools', 'calls': [{'tool': 'preferences.propose', 'occupants': 3}]},
        {'action': 'answer', 'intent': 'ask', 'reply': '你每月租金预算大概多少新币？如果还没确定，也可以先说一个范围。'}])
    response = post(agent, message, message_id='self-plus-subgroup')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['conversation_agent']['final_answer_valid'] and not body['conversation_agent']['errors'], body
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        assert task.preference_state == body['preference_state']
        value = next(value for value in task.preference_state['values'] if value['field'] == 'household.occupants')
        assert value['value'] == 3 and value['source_message_id'] == 'self-plus-subgroup'
        assert message[slice(*value['evidence_span'])] == value['evidence_text']
    calls = len(agent.calls)
    replay = post(agent, message, message_id='self-plus-subgroup')
    assert replay.status_code == 200 and replay.json()['replayed'] and len(agent.calls) == calls
    assert replay.json()['preference_state'] == body['preference_state']
