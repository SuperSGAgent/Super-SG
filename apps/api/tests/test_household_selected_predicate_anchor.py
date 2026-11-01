"""Count dependencies must start at a selected people predicate."""
import pytest
from test_budget_party_authority import public_action

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('transport', ['json', 'native'])
@pytest.mark.parametrize('count', [1, 2])
@pytest.mark.parametrize('unrelated', ['小房间可以', '预算1400', '需要有空调'])
def test_unrelated_selector_cannot_borrow_another_clauses_people(count, unrelated, transport):
    message = f'实际{count}个人入住；{unrelated}。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='unrelated-count')
    with pytest.raises(ValueError):
        tools.execute(public_action(message, {'occupants': count,
            'evidence_clauses': {'occupants': 1}}, transport))
    assert not tools.state.values and not tools.patch.operations


def test_clipped_same_clause_property_cannot_borrow_exclusive_person():
    message = 'I need a room for just me and a small room is acceptable.'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='same-clause')
    with pytest.raises(ValueError):
        tools.execute(UpdatePreferences(tool='preferences.propose', operations=[{
            'f': 'household.occupants', 'v': 1, 's': 'hard', 'q': 'a small room is acceptable'}]))
    assert not tools.state.values and not tools.patch.operations


@pytest.mark.parametrize('transport', ['json', 'native'])
def test_selected_role_keeps_original_contiguous_count_proof(transport):
    message = '实际入住的是弟弟。一个人入住。他要正常做饭。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='role-dependency')
    tools.execute(public_action(message, {'occupants': 1,
        'evidence_clauses': {'occupants': 0}}, transport))
    value = tools.state.values[0]
    assert value.value == 1 and value.evidence_text == '实际入住的是弟弟。一个人入住'
    assert message[slice(*value.evidence_span)] == value.evidence_text


@pytest.mark.parametrize('transport', ['json', 'native'])
def test_negated_alternative_amount_is_not_the_selected_current_budget(transport):
    message = 'My corrected room-rent ceiling is S$1,300 per month, not S$1,500.'
    good = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current-budget')
    good.execute(public_action(message, {'budget_ceiling_sgd': 1300,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}, transport))
    assert good.state.values[0].value == 1300
    for selector in (0, 1):
        bad = ConversationTools(ConversationContext(preferences=PreferenceState()),
            message=message, message_id='denied-budget')
        with pytest.raises(ValueError):
            bad.execute(public_action(message, {'budget_ceiling_sgd': 1500,
                'evidence_clauses': {'budget_ceiling_sgd': selector}}, transport))
        assert not bad.state.values


def test_whole_report_cannot_lend_denied_money_to_the_current_ceiling():
    message = 'My budget is S$1,300, not S$1,500.'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='whole-budget')
    with pytest.raises(ValueError):
        tools.execute(UpdatePreferences(tool='preferences.propose', operations=[{
            'f': 'budget.max_monthly_sgd', 'v': 1500, 's': 'hard', 'q': message}]))
    assert not tools.state.values


@pytest.mark.parametrize('transport', ['json', 'native'])
def test_helper_cannot_clip_own_nonresidence_from_exclusive_person_quote(transport):
    message = ('I want a private room for just me, but I am only helping and will not move in; '
        'the actual occupants are a couple.')
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='helper-denial')
    with pytest.raises(ValueError):
        tools.execute(public_action(message, {'occupants': 1,
            'evidence_clauses': {'occupants': 0}}, transport))
    assert not tools.state.values
