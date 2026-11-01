"""Newly discovered conditional/source authority gap, not a V3 regression."""
import json
from uuid import uuid4

import pytest

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferencePatchError, PreferenceState
from api.domain.rental_need_changes import ConversationWireStep
from api.llm.contracts import GenerationResult, GenerationUsage
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import native_step
from api.services.rental_preferences import (
    RentalPreferenceService,
    RentalPreferenceValidationError,
)


def public_action(message, changes, transport):
    if transport=='json':
        return ConversationWireStep.model_validate({'action':'tools','calls':[{'tool':'preferences.propose',**changes}]}).canonical(message).calls[0]
    payload={'tool_calls':[{'id':'actual-need','function':{'name':'update_requirements','arguments':json.dumps(changes)}}]}
    return native_step(GenerationResult(content=json.dumps(payload),model='offline',usage=GenerationUsage()),message=message)[0].calls[0]


@pytest.mark.parametrize('transport',['json','native'])
@pytest.mark.parametrize('message,changes',[
    ('如果预算1800，我就想租得宽敞一点。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('如果两个人住会怎样？',{'occupants':2,'evidence_clauses':{'occupants':0}}),
    ('如果可以，预算就改成1800；还没确定，不要直接保存。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':1}}),
    ('广告写“月租1800”，我只问这个报价。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('广告写：仅限两人入住。这不是我的人数。',{'occupants':2,'evidence_clauses':{'occupants':0}}),
    ('预算不是1800，而是1400。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('1800的预算够吗？我只是了解，不修改预算。',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('If my budget were 1800, I would consider a bigger room.',{'budget_ceiling_sgd':1800,'evidence_clauses':{'budget_ceiling_sgd':0}}),
    ('If two people moved in, would the rent change?',{'occupants':2,'evidence_clauses':{'occupants':0}}),
])
def test_public_budget_and_party_nonactual_proposals_do_not_enter_accepted_state(message,changes,transport):
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='nonactual')
    with pytest.raises(PreferencePatchError) as error:
        tools.execute(public_action(message,changes,transport))
    assert error.value.issue['reason']=='nonactual_requirement_evidence'
    assert tools.state==PreferenceState() and not tools.patch.operations


@pytest.mark.parametrize('transport',['json','native'])
@pytest.mark.parametrize('message,changes,expected',[
    ('每月预算上限1400，实际一个人入住。',{'budget_ceiling_sgd':1400,'occupants':1,'evidence_clauses':{'budget_ceiling_sgd':0,'occupants':1}},
        {'budget.max_monthly_sgd':1400,'household.occupants':1}),
    ('实际预算改为1400，实际就我一个人住。如果将来两个人住，预算可能1800。',
        {'budget_ceiling_sgd':1400,'occupants':1,'evidence_clauses':{'budget_ceiling_sgd':0,'occupants':1}},
        {'budget.max_monthly_sgd':1400,'household.occupants':1}),
    ('预算不是1800，而是1400。实际只有我一个人入住。',
        {'budget_ceiling_sgd':1400,'occupants':1,'evidence_clauses':{'budget_ceiling_sgd':1,'occupants':2}},
        {'budget.max_monthly_sgd':1400,'household.occupants':1}),
    ('预算1400，实际一个人。如果资料不够，请说明。',{'budget_ceiling_sgd':1400,'occupants':1},
        {'budget.max_monthly_sgd':1400,'household.occupants':1}),
    ('1400',{'budget_ceiling_sgd':1400},{'budget.max_monthly_sgd':1400}),
    ('预算1400想找房源',{'budget_ceiling_sgd':1400},{'budget.max_monthly_sgd':1400}),
    ('一个人。',{'occupants':1},{'household.occupants':1}),
])
def test_actual_fields_survive_separate_hypotheses_questions_and_bare_answers(message,changes,expected,transport):
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='actual')
    tools.execute(public_action(message,changes,transport))
    state=PreferenceState.model_validate_json(tools.state.model_dump_json())
    assert {v.field.value:v.value for v in state.values}==expected
    for value in state.values:
        assert value.source_message_id=='actual'
        assert message[slice(*value.evidence_span)]==value.evidence_text


@pytest.mark.parametrize('transport',['json','native'])
def test_invalid_later_hypothesis_does_not_rollback_separately_validated_actual_delta(transport):
    message='实际预算1400，实际一个人。如果将来两个人住，预算可能1800。'
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='mixed')
    tools.execute(public_action(message,{'budget_ceiling_sgd':1400,'occupants':1,
        'evidence_clauses':{'budget_ceiling_sgd':0,'occupants':1}},transport))
    accepted=tools.state.model_dump()
    with pytest.raises(PreferencePatchError):
        tools.execute(public_action(message,{'budget_ceiling_sgd':1800,'occupants':2,
            'evidence_clauses':{'budget_ceiling_sgd':3,'occupants':2}},transport))
    assert tools.state.model_dump()==accepted
    assert {o.field.value:o.value for o in tools.patch.operations}=={'budget.max_monthly_sgd':1400,'household.occupants':1}


@pytest.mark.parametrize('message,field,value,quote',[
    ('如果预算1800，我就想租得宽敞一点。','budget.max_monthly_sgd',1800,'预算1800'),
    ('如果两个人住会怎样？','household.occupants',2,'两个人住'),
    ('广告写“月租1800”，不修改我的预算。','budget.max_monthly_sgd',1800,'1800'),
    ('广告写：仅限两人入住。','household.occupants',2,'两人入住'),
    ('预算不是1800，而是1400。','budget.max_monthly_sgd',1800,'1800'),
])
def test_clipped_literal_compatibility_quote_cannot_discard_original_ownership(message,field,value,quote):
    # Narrow canonical compatibility probe, not an invented public original_span.
    call=UpdatePreferences(tool='preferences.propose',operations=[{'f':field,'v':value,'s':'hard','q':quote}])
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='clipped')
    with pytest.raises(PreferencePatchError):
        tools.execute(call)
    assert not tools.state.values


@pytest.mark.parametrize('message,field,value,quote',[
    ('如果预算1800，我就想租得宽敞一点。','budget.max_monthly_sgd',1800,'如果预算1800'),
    ('如果两个人住会怎样？','household.occupants',2,'如果两个人住会怎样'),
])
def test_real_commit_entry_revalidates_same_authority_before_task_assignment(monkeypatch,message,field,value,quote):
    from types import SimpleNamespace
    task=SimpleNamespace(preference_state=PreferenceState().model_dump(mode='json'))
    original=json.loads(json.dumps(task.preference_state))
    service=RentalPreferenceService(None)
    monkeypatch.setattr(service,'_owned_task',lambda *a,**kw:task)
    monkeypatch.setattr(service,'_existing_turn',lambda *a,**kw:None)
    monkeypatch.setattr(service,'_state',lambda *a,**kw:PreferenceState())
    patch=UpdatePreferences(tool='preferences.propose',operations=[{'f':field,'v':value,'s':'hard','q':quote}]).patch(0,'commit-probe',message)
    with pytest.raises(RentalPreferenceValidationError,match='actual owned assertion'):
        service.commit(user_id='isolated-pure',task_id=uuid4(),client_message_id='commit-probe',
            base_revision=0,message=message,digest='0'*64,patch=patch,proposed_profile=None,
            proposed_ready=False,assistant_reply='不保存假设需求。',model='offline',release_id=None,
            fallback_used=False,agent_managed=True)
    assert task.preference_state==original


@pytest.mark.parametrize('transport',['json','native'])
def test_hypothetical_clear_is_not_authority_to_remove_an_accepted_budget(transport):
    initial='预算1400，实际一个人入住'
    seed=ConversationTools(ConversationContext(preferences=PreferenceState()),message=initial,message_id='seed')
    seed.execute(public_action(initial,{'budget_ceiling_sgd':1400,'occupants':1},transport))
    old=seed.state
    message='如果取消预算，会有什么不同？'
    tools=ConversationTools(ConversationContext(preferences=old),message=message,message_id='hypo-clear')
    with pytest.raises(PreferencePatchError):
        tools.execute(public_action(message,{'clear_fields':['budget_ceiling_sgd']},transport))
    assert tools.state==old and not tools.patch.operations
    actual='取消预算，人数不变。如果两个人住会怎样？'
    tools=ConversationTools(ConversationContext(preferences=old),message=actual,message_id='clear')
    tools.execute(public_action(actual,{'clear_fields':['budget_ceiling_sgd']},transport))
    assert {v.field.value:v.value for v in tools.state.values}=={'household.occupants':1}


ENGLISH_MIXED = ('My actual budget is 1400 and I am moving in alone. '
                 'If two of us moved in later, the budget might be 1800. '
                 'Keep the actual one-person search.')


@pytest.mark.parametrize('transport', ['json', 'native', 'canonical'])
@pytest.mark.parametrize('actual', [True, False])
def test_original_mixed_quote_proves_only_its_actual_numeric_assertions(transport, actual):
    from api.domain.conversation_agent import source_clauses
    message = ENGLISH_MIXED
    quote = source_clauses(message)[0]
    values = {'budget_ceiling_sgd': 1400 if actual else 1800,
              'occupants': 1 if actual else 2}
    if transport == 'canonical':
        call = UpdatePreferences(tool='preferences.propose', operations=[
            {'f': field, 'v': values[key], 's': 'hard', 'q': quote}
            for key, field in [('budget_ceiling_sgd', 'budget.max_monthly_sgd'),
                               ('occupants', 'household.occupants')]])
    else:
        call = public_action(message, {**values, 'evidence_clauses': {
            'budget_ceiling_sgd': 0, 'occupants': 0}}, transport)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
                              message=message, message_id='english-mixed')
    if actual:
        tools.execute(call)
        assert {v.field.value: v.value for v in tools.state.values} == {
            'budget.max_monthly_sgd': 1400, 'household.occupants': 1}
        for value in tools.state.values:
            assert value.evidence_text == quote
            assert message[slice(*value.evidence_span)] == quote
    else:
        with pytest.raises(PreferencePatchError):
            tools.execute(call)
        assert not tools.state.values and not tools.patch.operations


@pytest.mark.parametrize('assertion,accepted', [
    ('My budget is 1400.50 and I am moving in alone', True),
    ('My name is J. Smith. My budget is 1400 and I am staying alone', True),
    ('My budget is 1400 and I move in alone', True),
    ('My budget is 1400 and I am hiking alone', False),
    ('My budget is 1400 and I am not moving in alone', False),
    ('My budget is 1400 and the landlord is moving in alone', False),
    ('The landlord said I am moving in alone', False),
    ('The example says “I am moving in alone”', False),
    ('If my budget were 1400, I am moving in alone', False),
])
def test_mixed_scope_solo_occupancy_needs_own_actual_residence_assertion(assertion, accepted):
    message = assertion + '. If two of us moved in later, the budget might be 1800.'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
                              message=message, message_id='solo-scope')
    call = UpdatePreferences(tool='preferences.propose', operations=[
        {'f': 'household.occupants', 'v': 1, 's': 'hard', 'q': message}])
    if accepted:
        tools.execute(call)
        assert tools.state.values[0].value == 1
        assert tools.state.values[0].evidence_text == message
        assert tools.state.values[0].evidence_span == (0, len(message))
    else:
        with pytest.raises(PreferencePatchError):
            tools.execute(call)
        assert not tools.state.values
