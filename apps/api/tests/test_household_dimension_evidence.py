"""A proposed household count must have actual people, not item/room, evidence."""
import json
from pathlib import Path

import pytest

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.conversation_tools import ConversationTools

GOLD = json.loads((Path(__file__).parent / 'fixtures/household_dimension_gold.json').read_text())


def prior_for(case):
    state = PreferenceState()
    if case['pending_question_field']:
        state.consultation.last_question_fields = (F(case['pending_question_field']),)
    return state


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
@pytest.mark.parametrize('business', [True, False])
def test_authored_household_dimensions_through_shared_staging(case, business):
    message = case['message']
    tools = ConversationTools(ConversationContext(preferences=prior_for(case)), message=message, message_id='dimension')
    def execute():
        call = (RentalNeedChanges(occupants=case['proposed_occupants']).to_action(message) if business else
            UpdatePreferences(tool='preferences.propose', operations=[{'f': 'household.occupants',
                'v': case['proposed_occupants'], 's': 'hard', 'q': message}]))
        tools.execute(call)
    if case['admit']:
        execute()
        state = PreferenceState.model_validate_json(tools.state.model_dump_json())
        value = next(value for value in state.values if value.field == F.HOUSEHOLD_OCCUPANTS)
        assert value.value == case['proposed_occupants']
        assert message[slice(*value.evidence_span)] == value.evidence_text
    else:
        with pytest.raises(ValueError):
            execute()
        assert not tools.state.values and not tools.patch.operations


def test_current_full_report_count_proves_clipped_actor_but_keeps_original_span():
    message = '实际入住的是弟弟。一个人入住。他要正常做饭。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='full-count')
    tools.execute(RentalNeedChanges(occupants=1, evidence_clauses={'occupants': 0}).to_action(message))
    value = next(value for value in tools.state.values if value.field == F.HOUSEHOLD_OCCUPANTS)
    assert value.value == 1 and value.evidence_text == '实际入住的是弟弟。一个人入住'
    assert message[slice(*value.evidence_span)] == value.evidence_text


@pytest.mark.parametrize('message', [
    '实际入住的是妈妈。广告说两个人可以入住。',
    '实际入住的是妈妈。如果两个人入住会怎样？',
    '实际入住的是妈妈。一个人住。另外两个人住。',
])
def test_actor_quote_cannot_borrow_nonactual_or_ambiguous_full_report_count(message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='not-count')
    with pytest.raises(ValueError):
        tools.execute(RentalNeedChanges(occupants=2, evidence_clauses={'occupants': 0}).to_action(message))
    assert not tools.state.values


@pytest.mark.parametrize('message', ['两人或者三人入住', '两个人入住。三个人入住。'])
def test_whole_report_with_competing_actual_counts_does_not_choose_one(message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='competing-count')
    with pytest.raises(ValueError):
        tools.execute(RentalNeedChanges(occupants=2).to_action(message))
    assert not tools.state.values


@pytest.mark.parametrize('prefix,accepted', [
    ('我们一家三口，', True), ('如果我们一家三口，', False),
    ('房东说我们一家三口，', False), ('我们一家四口，', False),
    ('我们一家三口。朋友是', False),
])
def test_adjacent_family_composition_binds_owned_explicit_total(prefix, accepted):
    message = prefix + '两名成人一个孩子，要整租。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='family')
    call = UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'household.occupants', 'v': 3, 's': 'hard', 'q': '两名成人一个孩子'}])
    if accepted:
        tools.execute(call)
        value = tools.state.values[0]
        assert value.value == 3 and value.evidence_text == '我们一家三口，两名成人一个孩子'
    else:
        with pytest.raises(ValueError):
            tools.execute(call)
