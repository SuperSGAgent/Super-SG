"""Numeric punctuation stays literal; model proposals still need real authority."""
import pytest
from test_budget_party_authority import public_action

from api.domain.conversation_agent import ConversationContext, source_clauses
from api.domain.preferences import PreferencePatchError, PreferenceState
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('transport', ['json', 'native'])
@pytest.mark.parametrize('amount', [1500, 1300, 12500])
def test_grouped_budget_is_one_original_clause_and_keeps_exact_evidence(transport, amount):
    message = f'My room-rent ceiling is S${amount:,} per month; utilities are separate.'
    quote = message.split(';')[0]
    assert source_clauses(message) == (quote, 'utilities are separate.')
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='grouped-budget')
    tools.execute(public_action(message, {'budget_ceiling_sgd': amount,
        'evidence_clauses': {'budget_ceiling_sgd': 0}}, transport))
    saved = tools.state.values[0]
    assert saved.value == amount and saved.evidence_text == quote
    assert message[slice(*saved.evidence_span)] == quote


@pytest.mark.parametrize('message', [
    'The ad says room rent is S$1,500 per month.',
    'If my budget were S$1,500 per month, would that work?',
    'My budget is not S$1,500; it is S$1,300.',
])
@pytest.mark.parametrize('transport', ['json', 'native'])
def test_numeric_integrity_does_not_authorize_source_conditional_or_denied_budget(message, transport):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='not-a-budget')
    with pytest.raises(PreferencePatchError):
        tools.execute(public_action(message, {'budget_ceiling_sgd': 1500,
            'evidence_clauses': {'budget_ceiling_sgd': 0}}, transport))
    assert not tools.state.values


def test_ordinary_coordinate_commas_still_delimit_and_notes_do_not_create_values():
    assert source_clauses('Budget 1500, one person，near work。') == (
        'Budget 1500', 'one person', 'near work')
    assert source_clauses('1,23; 1,2345; 1,234,567') == ('1', '23', '1', '2345', '1,234,567')
