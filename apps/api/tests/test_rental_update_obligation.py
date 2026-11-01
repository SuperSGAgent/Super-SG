"""Rejected payloads identify unfinished targets, never accepted renter facts."""
import json
from types import SimpleNamespace

import pytest

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.domain.rental_update_obligation import (
    CurrentUpdateObligation,
    UpdateTarget,
    action_targets,
    rejected_targets,
    staged_current_targets,
)
from api.services.conversation_tools import ConversationTools
from api.services.rental_update_closure import unresolved_update_receipt


def target(field, action='set'):
    return UpdateTarget(field=field, action=action)


def generation(*calls):
    return SimpleNamespace(content=json.dumps({'action': 'tools', 'calls': list(calls)}))


def tools(message='预算500，一个人'):
    return ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='current')


def budget():
    return UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard', 'q': '预算500'}])


def test_save_only_malformed_business_action_has_targets_without_discovery():
    raw = generation({'tool': 'preferences.propose', 'occupants': 1,
        'cooking_minimum': 'normal', 'landlord_cohabitation_accepted': False,
        'save_only_quote': '只保存'})
    targets = rejected_targets(raw)
    assert set(targets) == {target('household.occupants'), target('cooking.required'), target('landlord_resident.accepted')}
    assert 'normal' not in json.dumps([item.model_dump() for item in targets])


def test_partial_or_unrelated_retry_does_not_clear_rejected_siblings():
    obligation = CurrentUpdateObligation(source_message_id='current').reject((
        target('household.occupants'), target('cooking.required')))
    t = tools()
    call = budget()
    t.execute(call)
    obligation = obligation.accept(staged_current_targets(call, t, 'current'), source_message_id='current')
    assert len(obligation.unresolved) == 2
    call = UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'household.occupants', 'v': 1, 's': 'hard', 'q': '一个人'}])
    t.execute(call)
    obligation = obligation.accept(staged_current_targets(call, t, 'current'), source_message_id='current')
    assert obligation.unresolved == (target('cooking.required'),)
    receipt = unresolved_update_receipt(t, obligation)
    assert '500' in receipt.reply and '另有修改尚未应用' in receipt.reply
    assert not receipt.listing_ids


def test_full_current_validated_retry_closes_exact_targets():
    t = tools()
    call = UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'budget.max_monthly_sgd', 'v': 500, 's': 'hard', 'q': '预算500'},
        {'f': 'household.occupants', 'v': 1, 's': 'hard', 'q': '一个人'}])
    obligation = CurrentUpdateObligation(source_message_id='current').reject(action_targets(call.model_dump(mode='json')))
    t.execute(call)
    assert not obligation.accept(staged_current_targets(call, t, 'current'), source_message_id='current').unresolved


def test_already_current_validated_evidence_not_rejected_values_can_cover_same_target():
    t = tools()
    call = budget()
    t.execute(call)
    obligation = CurrentUpdateObligation(source_message_id='current').accept(
        staged_current_targets(call, t, 'current'), source_message_id='current')
    obligation = obligation.reject((target('budget.max_monthly_sgd'), target('cooking.required')))
    assert obligation.unresolved == (target('cooking.required'),)
    assert t.state.values[0].value == 500  # no rejected payload value exists in this ledger


def test_factual_malformed_action_does_not_create_a_business_obligation():
    assert rejected_targets(generation({'tool': 'places.lookup', 'query': 'NUS'})) == ()
    assert rejected_targets(SimpleNamespace(content='not even an action')) == ()


def test_empty_noop_and_foreign_source_cannot_claim_current_completion():
    obligation = CurrentUpdateObligation(source_message_id='current').reject((target('household.occupants'),))
    assert obligation.accept((), source_message_id='current') == obligation
    assert obligation.accept((target('household.occupants'),), source_message_id='foreign') == obligation
    t = tools()
    call = UpdatePreferences(tool='preferences.propose')
    t.execute(call)
    assert not staged_current_targets(call, t, 'current')


def test_same_value_noop_requires_current_literal_not_revision_or_old_state():
    old = tools()
    old.execute(budget())
    obligation = CurrentUpdateObligation(source_message_id='current').reject((target('budget.max_monthly_sgd'),))
    for message, resolved in [('预算500', True), ('只是问押金', False)]:
        t = ConversationTools(ConversationContext(preferences=old.state), message=message, message_id='current')
        call = budget()
        t.execute(call)
        updated = obligation.accept(staged_current_targets(call, t, 'current'), source_message_id='current')
        assert bool(updated.unresolved) is not resolved


def test_reset_or_remove_action_does_not_discharge_an_unrelated_set():
    obligation = CurrentUpdateObligation(source_message_id='current').reject((target('cooking.required'),))
    for proof in [target('reset', 'reset'), target('cooking.required', 'remove')]:
        assert obligation.accept((proof,), source_message_id='current').unresolved == obligation.unresolved


def test_native_registry_targets_are_names_only_and_save_only_is_not_a_need():
    payload = {'tool_calls': [{'function': {'name': 'update_requirements',
        'arguments': json.dumps({'budget_ceiling_sgd': 'INVALID', 'lease_is_mandatory': True})}}]}
    assert set(rejected_targets(SimpleNamespace(content=json.dumps(payload)))) == {
        target('budget.max_monthly_sgd'), target('lease.term')}
    assert action_targets({'tool': 'preferences.propose', 'save_only_quote': '暂停'}) == ()


@pytest.mark.parametrize('calls', [
    [{'tool': 'preferences.propose', 'clear_fields': 'household.occupants'}],
    [{'tool': 'preferences.propose', 'acknowledgements': {'f': 'household.occupants'}}],
    [{'tool': 'preferences.propose', 'acknowledgements': ['invalid']}],
    [{'tool': 'preferences.propose', 'acknowledgements': None}],
    [{'tool': 'preferences.propose', 'operations': {'f': 'household.occupants'}}],
    {'tool': 'preferences.propose', 'clear_fields': 123},
    'preferences.propose',
])
def test_malformed_declared_business_shapes_remain_opaque_not_silently_complete(calls):
    targets = rejected_targets(SimpleNamespace(content=json.dumps({'action': 'tools', 'calls': calls})))
    assert target('unknown', 'unknown') in targets
    assert CurrentUpdateObligation(source_message_id='current').reject(targets).unresolved


@pytest.mark.parametrize('native', ['update_requirements', ['update_requirements'],
    [{'function': 'update_requirements'}], [{'function': {'name': 'update_requirements', 'arguments': 'null'}}]])
def test_malformed_named_native_action_keeps_opaque_unresolved_target(native):
    targets = rejected_targets(SimpleNamespace(content=json.dumps({'tool_calls': native})))
    assert targets == (target('unknown', 'unknown'),)
