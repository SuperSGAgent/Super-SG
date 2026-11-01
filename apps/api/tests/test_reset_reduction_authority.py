"""Whole reset authority is distinct from ordinary per-condition clears."""
from dataclasses import replace

import pytest
from test_rental_constraint_fidelity import preference

from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.reset_reduction import bind_server_reset


def setup_case():
    prior = PreferenceState(values=(preference('landlord_resident.accepted', True),))
    message = '重新开始，只保存，需要做饭'
    patch = PreferencePatch(base_revision=prior.revision, operations=(
        PreferenceOperation(op='remove', field='landlord_resident.accepted',
                            source_message_id='current', evidence_text='重新开始'),))
    command = bind_server_reset(prior=prior, patch=patch, message=message,
        source_id='current', quote='重新开始', fields={'landlord_resident.accepted'})
    return prior, message, patch, command


def apply(prior, message, patch, command=None):
    return apply_preference_patch(prior, patch, client_message_id='current',
        user_message=message, proposed_profile=None, strict_proposal=True,
        reset_reduction=command)


def test_generated_reset_removal_clears_old_room_requirement():
    prior, message, patch, command = setup_case()
    assert not apply(prior, message, patch, command).state.values
    assert prior.values[0].value is True


def test_same_patch_without_server_command_is_not_a_named_clear():
    prior, message, patch, _ = setup_case()
    with pytest.raises(ValueError):
        apply(prior, message, patch)


@pytest.mark.parametrize('change', ['message', 'source', 'quote', 'field', 'prior', 'patch', 'wire'])
def test_reset_authority_cannot_be_reused_for_another_delta(change):
    prior, message, patch, command = setup_case()
    if change == 'message':
        message += '，现在不重置'
    elif change == 'source':
        command = replace(command, source_id='foreign')
    elif change == 'quote':
        command = replace(command, quote='广告说重新开始')
    elif change == 'field':
        patch = patch.model_copy(update={'operations': (patch.operations[0].model_copy(
            update={'field': PreferenceField.PRIVATE_BATHROOM_REQUIRED}),)})
    elif change == 'prior':
        prior = prior.model_copy(update={'revision': prior.revision + 1})
    elif change == 'patch':
        patch = patch.model_copy(update={'operations': ()})
    else:
        command = {'quote': command.quote, 'fields': list(command.fields)}
    with pytest.raises(ValueError):
        apply(prior, message, patch, command)


def test_reset_command_never_exempts_a_new_set():
    prior, message, patch, _ = setup_case()
    message += '，广告写有泳池'
    patch = patch.model_copy(update={'operations': (*patch.operations,
        PreferenceOperation(op='set', field='private_bathroom.required', value=True, strength='hard',
            source_message_id='current', evidence_text='广告写有泳池'))})
    command = bind_server_reset(prior=prior, patch=patch, message=message,
        source_id='current', quote='重新开始', fields={'landlord_resident.accepted'})
    with pytest.raises(ValueError):
        apply(prior, message, patch, command)
