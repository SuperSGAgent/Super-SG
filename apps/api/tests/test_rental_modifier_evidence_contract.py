"""Captured modifier/clause schema and authority boundaries, no model calls."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import (
    ConversationWireStep,
    RentalNeedArgumentError,
    RentalNeedChanges,
)
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import NATIVE_TOOLS

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_intake_protocol_gold.json').read_text())


def test_captured_modifier_field_is_valid_in_both_json_and_native_evidence_contracts():
    payload = GOLD['rejected_proposals'][1]
    wire = ConversationWireStep.model_validate(payload)
    assert wire.calls[0].commute_is_mandatory is True
    native_model = NATIVE_TOOLS['update_requirements'][1]
    native = native_model.model_validate({k:v for k,v in payload['calls'][0].items() if k != 'tool'})
    assert native.evidence_clauses['commute_is_mandatory'] == 3
    for model in (ConversationWireStep, native_model):
        assert 'commute_is_mandatory' in json.dumps(model.model_json_schema()['properties' if model is native_model else '$defs'])


def test_canonical_hard_limit_keeps_literal_combined_value_and_strength_evidence():
    message = '公共交通30分钟内，必须达到这个通勤上限'
    action = RentalNeedChanges(commute_limit_minutes=30, commute_is_mandatory=True,
        evidence_clauses={'commute_limit_minutes':0, 'commute_is_mandatory':1}).to_action(message)
    operation = action.operations[0]
    assert operation.f.value == 'commute.max_minutes' and operation.v == 30
    assert operation.s.value == 'hard' and operation.q == message


def test_strength_alias_alone_can_bind_the_associated_value_without_being_stored_as_a_field():
    action = RentalNeedChanges(commute_limit_minutes=30, commute_is_mandatory=True,
        evidence_clauses={'commute_is_mandatory':0}).to_action('公共交通必须30分钟内。预算暂不调整')
    assert len(action.operations) == 1
    assert action.operations[0].q == '公共交通必须30分钟内'
    assert action.operations[0].f.value == 'commute.max_minutes'
    lease = RentalNeedChanges(lease_term='一年', lease_is_mandatory=True,
        evidence_clauses={'lease_is_mandatory':0}).to_action('至少租一年。其他不变')
    assert lease.operations[0].s.value == 'hard' and lease.operations[0].q == '至少租一年'


@pytest.mark.parametrize('key', ['unknown_field','commute_is_required','household.occupants'])
def test_undeclared_evidence_keys_are_not_ignored(key):
    with pytest.raises(ValidationError):
        RentalNeedChanges(commute_limit_minutes=30, evidence_clauses={key:0})


@pytest.mark.parametrize('changes', [
    {'commute_limit_minutes':30,'evidence_clauses':{'commute_is_mandatory':0}},
    {'commute_is_mandatory':True,'evidence_clauses':{'commute_is_mandatory':0}},
    {'lease_term':'一年','evidence_clauses':{'lease_is_mandatory':0}},
])
def test_evidence_cannot_synthesize_an_absent_strength_or_value(changes):
    with pytest.raises(RentalNeedArgumentError):
        RentalNeedChanges(**changes).to_action('公共交通必须30分钟内，至少租一年')


@pytest.mark.parametrize('index', [-1,100,True,'0'])
def test_evidence_index_is_closed_strict_and_bounded(index):
    with pytest.raises(ValidationError):
        RentalNeedChanges(commute_limit_minutes=30, commute_is_mandatory=True,
            evidence_clauses={'commute_is_mandatory':index})


def test_valid_evidence_keys_do_not_weaken_current_user_entity_literal_guard():
    message = '公共交通必须30分钟内，其他地点不变'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='actual')
    action = RentalNeedChanges(school='NTU南洋商学院', commute_limit_minutes=30, commute_is_mandatory=True,
        evidence_clauses={'commute_limit_minutes':0,'commute_is_mandatory':0,'school':1}).to_action(message)
    with pytest.raises(ValueError, match='ENTITY_VALUE_REQUIRES_USER_LITERAL'):
        tools.execute(action)
    assert not tools.state.values


def test_rejected_action_detection_is_transport_parity_without_adopting_any_values():
    from types import SimpleNamespace

    from api.services.conversation_transport import rejected_housing_update
    assert rejected_housing_update(SimpleNamespace(content=json.dumps(GOLD['rejected_proposals'][0])))
    assert rejected_housing_update(SimpleNamespace(content=json.dumps({'tool_calls':[
        {'function':{'name':'update_requirements','arguments':'invalid JSON rejected'}},
        {'function':{'name':'search_listings','arguments':'{}'}},
    ]})))
    for payload in ({'action':'answer','reply':'已保存'},
        {'action':'tools','calls':[{'tool':'places.lookup'}]},
        {'action':'tools','calls':[{'tool':'preferences.propose'},{'tool':'places.lookup'}]}):
        assert not rejected_housing_update(SimpleNamespace(content=json.dumps(payload)))


@pytest.mark.parametrize('message', ['广告写没有宠物和访客', '假设没有宠物和访客', '朋友说没有宠物和访客', '“没有宠物和访客”是广告原话'])
def test_valid_modifier_key_never_grants_current_pet_choice_from_source_or_hypothetical(message):
    with pytest.raises(RentalNeedArgumentError, match='PETS_REQUIRES_CURRENT_USER_CHOICE'):
        RentalNeedChanges(pets='none', commute_limit_minutes=30, commute_is_mandatory=True,
            evidence_clauses={'commute_is_mandatory':0}).to_action(message)


def test_original_first_submit_full_current_message_canonicalizes_without_dropping_pet_or_hard_limit():
    action = ConversationWireStep.model_validate(GOLD['rejected_proposals'][0]).canonical(GOLD['message'])
    operations = {op.f.value:op for op in action.calls[0].operations}
    assert operations['household.pets'].v == 'none'
    assert operations['policy.visitors'].v == 'not_required'
    assert operations['household.occupants'].v == 2
    assert operations['budget.max_monthly_sgd'].v == 1887
    assert operations['commute.max_minutes'].v == 30
    assert operations['commute.max_minutes'].s.value == 'hard'
    assert all(op.q in GOLD['message'] for op in operations.values())
