"""Shared-bath acceptance and an explicit soft ensuite bonus are compatible."""
import pytest
from test_budget_party_authority import public_action
from test_owned_couple_actor import PRIOR, bind

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.rental_need_changes import RentalNeedChanges
from api.services.conversation_tools import ConversationTools

MESSAGE = '我可以共用浴室；独卫有更好，但不是必须。'


@pytest.mark.parametrize('transport', ['json', 'native'])
def test_clause_selector_retains_complete_modality_without_changing_proposed_value(transport):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=MESSAGE, message_id='current')
    call = public_action(MESSAGE, {'private_bathroom_required': True,
        'soft_fields': ['private_bathroom_required'], 'evidence_clauses': {'private_bathroom_required': 1}}, transport)
    tools.execute(call)
    saved = tools.state.values[0]
    assert saved.value is True and saved.strength.value == 'soft'
    assert saved.evidence_text == '独卫有更好，但不是必须'
    assert MESSAGE[slice(*saved.evidence_span)] == saved.evidence_text


@pytest.mark.parametrize('value,strength,accepted', [(True, 'soft', True), (True, 'hard', False), (False, 'hard', False)])
def test_complete_quote_cannot_drop_bonus_or_harden_shared_bath_acceptance(value, strength, accepted):
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'private_bathroom.required',
        'value': value, 'strength': strength, 'source_message_id': 'current', 'evidence_text': MESSAGE[:-1]}])
    kwargs = {'client_message_id': 'current', 'user_message': MESSAGE, 'proposed_profile': None, 'strict_proposal': True}
    if accepted:
        assert apply_preference_patch(PreferenceState(), patch, **kwargs).state.values[0].strength.value == 'soft'
    else:
        with pytest.raises(ValueError):
            apply_preference_patch(PreferenceState(), patch, **kwargs)


@pytest.mark.parametrize('message', [
    '我必须独卫；我可以共用浴室；独卫有更好，但不是必须。',
    '独卫不是我的条件；独卫有更好，但不是必须。',
    '我可以共用浴室；独卫有更好，但不是必须；独卫不再是我的条件。',
    '我可以共用浴室；独卫有更好，但不是必须；独卫并非我的条件。',
    '我可以共用浴室；独卫有更好，但不是必须；请清除独卫这个条件。',
    '我可以共用浴室；独卫有更好，但不是必须；请取消独卫要求。',
    '广告写“我可以共用浴室；独卫有更好，但不是必须”。',
    '如果我可以共用浴室，独卫有更好，但不是必须。',
])
def test_true_hard_conflicts_actual_cancellation_and_unowned_proofs_remain_rejected(message):
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'private_bathroom.required',
        'value': True, 'strength': 'soft', 'source_message_id': 'current', 'evidence_text': message[:-1]}])
    with pytest.raises(ValueError):
        apply_preference_patch(PreferenceState(), patch, client_message_id='current', user_message=message,
            proposed_profile=None, strict_proposal=True)


def test_current_owned_group_retains_optional_bonus_after_shared_bath_consent():
    message = '他们确认：表姐和先生是马来西亚华人夫妻，两人独用同一间。我是男帮忙者，不入住。他们能和屋主住、共用浴室；独卫有更好，但不是必须。'
    actor = bind(PRIOR, message)
    identity = {'owner_id': 'owner', 'task_id': 'task', 'epoch': 0, 'message_id': 'current'}
    from api.domain.conversation_agent import source_clauses
    index = source_clauses(message).index('独卫有更好')
    call = RentalNeedChanges(private_bathroom_required=True, soft_fields=('private_bathroom_required',),
        evidence_clauses={'private_bathroom_required': index}).to_action(message,
            actor_context=actor, owned_context=identity)
    patch = call.patch(0, 'current', message)
    result = apply_preference_patch(PreferenceState(), patch, client_message_id='current', user_message=message,
        proposed_profile=None, strict_proposal=True, actor_context=actor, owned_context=identity).state
    assert result.values[0].value is True and result.values[0].strength.value == 'soft'


@pytest.mark.parametrize('negation', ['不是', '不再是', '并非', '并不是'])
def test_negative_requirement_membership_remains_a_signed_false_not_positive_permission(negation):
    message = '独卫' + negation + '我的条件。'
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': 'private_bathroom.required',
        'value': False, 'strength': 'hard', 'source_message_id': 'current', 'evidence_text': message[:-1]}])
    result = apply_preference_patch(PreferenceState(), patch, client_message_id='current',
        user_message=message, proposed_profile=None, strict_proposal=True).state
    assert result.values[0].value is False
