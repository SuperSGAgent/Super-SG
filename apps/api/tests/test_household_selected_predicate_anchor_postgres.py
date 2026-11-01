"""The durable writer shares predicate/denial checks with model staging."""
import pytest
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import agent, postgres_engine  # noqa: F401

from api.domain.conversation_agent import UpdatePreferences
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.rental_preferences import (
    RentalPreferenceService,
    RentalPreferenceValidationError,
)


@pytest.mark.parametrize('message,field,value,quote,admit', [
    ('I need a room for just me; a small room is acceptable.',
        'household.occupants', 1, 'a small room is acceptable', False),
    ('实际入住的是弟弟。一个人入住。', 'household.occupants', 1, '实际入住的是弟弟', True),
    ('实际入住的是弟弟和妹妹。两个人入住。', 'household.occupants', 2, '实际入住的是弟弟和妹妹', True),
    ('My ceiling is S$1,300, not S$1,500.', 'budget.max_monthly_sgd', 1500, 'My ceiling is S$1,300', False),
    ('My ceiling is S$1,300, not S$1,500.', 'budget.max_monthly_sgd', 1300, 'My ceiling is S$1,300', True),
    ('I want a private room for just me, but I am only helping and will not move in; the actual occupants are a couple.',
        'household.occupants', 1, 'I want a private room for just me', False),
    ('My budget is not more than S$1,400 per month.', 'budget.max_monthly_sgd', 1400,
        'My budget is not more than S$1,400 per month', True),
    ('The number of occupants is not more than 2 people.', 'household.occupants', 2,
        'The number of occupants is not more than 2 people', False),
    ('月租控制在一千六以内', 'budget.max_monthly_sgd', 1600, '月租控制在一千六以内', True),
])
def test_durable_selected_predicate_denial_and_replay(agent, message, field, value, quote, admit):  # noqa: F811
    call = UpdatePreferences(tool='preferences.propose', operations=[{
        'f': field, 'v': value, 's': 'hard', 'q': quote}])
    with agent.factory.begin() as session:
        service = RentalPreferenceService(session)
        args = dict(user_id=USER_ID, task_id=agent.task, client_message_id='selected-count-sql', base_revision=0,  # noqa: C408
            message=message, digest='c' * 64, patch=call.patch(0, 'selected-count-sql', message),
            proposed_profile=None, proposed_ready=False, assistant_reply='已按原文处理需求。',
            model='offline-contract', release_id=None, fallback_used=False, agent_managed=True)
        if admit:
            body = service.commit(**args)
            replay = service.commit(**args)
            assert replay['replayed'] and replay['preference_state'] == body['preference_state']
        else:
            with pytest.raises(RentalPreferenceValidationError):
                service.commit(**args)
    with agent.factory() as session:
        task = session.get(UserTask, agent.task)
        turns = list(session.scalars(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task)))
        if admit:
            assert len(turns) == 1 and task.preference_revision == 1
            saved = next(v for v in task.preference_state['values'] if v['field'] == field)
            assert saved['value'] == value
            assert message[slice(*saved['evidence_span'])] == saved['evidence_text']
        else:
            assert not turns and task.preference_revision == 0 and not task.preference_state['values']
