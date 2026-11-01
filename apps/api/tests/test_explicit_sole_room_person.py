"""Exclusive person evidence is not room size, helper identity or a value default."""
import pytest
from test_budget_party_authority import public_action

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferencePatchError, PreferenceState
from api.domain.rental_language import household_counts
from api.services.conversation_tools import ConversationTools


@pytest.mark.parametrize('transport', ['json', 'native'])
@pytest.mark.parametrize('message', [
    'I still need a private room for just me.',
    'I need a bedroom for only me.',
])
def test_explicit_exclusive_person_saves_only_model_proposed_one(transport, message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='sole-current')
    tools.execute(public_action(message, {'occupants': 1, 'evidence_clauses': {'occupants': 0}}, transport))
    saved = tools.state.values[0]
    assert saved.value == 1 and message[slice(*saved.evidence_span)] == saved.evidence_text


@pytest.mark.parametrize('message', [
    'I need a private room for my own stay.',
    'A small room is fine.',
    'I need a private room, not just me.',
    'I need a private room for not just me.',
    'I need a private room for just me and my partner.',
    'I need a private room for just me with my partner.',
    'I need a room for just me, and my partner.',
    'I need a room for just me, plus a friend.',
    'I need a room for just me — and my partner.',
    'I need a room for just me; my partner will live there too.',
    "I don't need a room for just me.",
    'If I needed a private room for just me, would it cost less?',
    'The ad says “a private room for just me”.',
    'I would like a private room for just me, but I am only helping and will not move in; the actual occupants are the same couple.',
])
def test_unowned_or_nonexclusive_person_proposal_never_saves_one(message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='not-sole-current')
    with pytest.raises(PreferencePatchError):
        tools.execute(public_action(message, {'occupants': 1, 'evidence_clauses': {'occupants': 0}}, 'json'))
    assert not tools.state.values


def test_no_person_count_from_ownership_size_or_coordinated_exclusivity():
    for quote in ('my own private room', 'a small room', 'room for just me and my partner',
                  'room for not just me', 'room for just me with my partner'):
        assert household_counts(quote) == set()
