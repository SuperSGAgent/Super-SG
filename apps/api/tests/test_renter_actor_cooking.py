"""Original comparison row2 actor-dependent need must survive canonical reload."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_rental_decision_pipeline import room

from api.domain.conversation_agent import ContextNote, ConversationContext
from api.domain.cooking_need import (
    affirmative_cooking_minimum,
    effective_cooking_minimum,
    quoted_cooking_minimum,
    validate_cooking_transition,
)
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_decision import decision_evidence
from api.domain.rental_need_changes import (
    ConversationWireStep,
    RentalNeedArgumentError,
    RentalNeedChanges,
)
from api.domain.rental_user_choices import project_user_choices
from api.llm.contracts import GenerationResult, GenerationUsage
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import json_step, native_step

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_actor_cooking_gold.json').read_text())
ENVELOPE = '实际入住的是弟弟，一个男生，不是我住。他需要正常做饭'


def previous():
    return PreferenceState.model_validate(GOLD['previous_response']['preference_state'])


def context():
    return ConversationContext(preferences=previous(), notes=tuple(ContextNote.model_validate(n) for n in GOLD['previous_response']['notes']),
        recent_dialogue=({'role':'user','content':GOLD['previous_message']},))


def captured_step(payload, transport):
    if transport == 'json':
        return json_step(SimpleNamespace(value=ConversationWireStep.model_validate(payload),generation=None),
            message=GOLD['message'],preference_state=previous())
    call = payload['calls'][0]
    raw = {'tool_calls':[{'id':'retained','function':{'name':'update_requirements',
        'arguments':json.dumps({k:v for k,v in call.items() if k != 'tool'},ensure_ascii=False)}}]}
    return native_step(GenerationResult(content=json.dumps(raw),model='retained-not-live',usage=GenerationUsage()),
        message=GOLD['message'],preference_state=previous())[0]


@pytest.mark.parametrize('transport',['json','native'])
@pytest.mark.parametrize('attempt',[0,1])
def test_both_actual_rejected_payloads_preserve_actor_proof_and_apply_atomic_delta(transport, attempt):
    message = GOLD['message']
    step = captured_step(GOLD['proposals'][attempt], transport)
    action = step.calls[0]
    op = next(o for o in action.operations if o.f.value == 'cooking.required')
    assert op.q == ENVELOPE and op.q in message and op.v is True
    tools = ConversationTools(context(),message=message,message_id='current')
    tools.execute(action)
    state = PreferenceState.model_validate_json(tools.state.model_dump_json())
    values = {v.field.value:v for v in state.values}
    assert values['household.occupants'].value == 1
    assert values['landlord_resident.accepted'].value is False
    assert values['budget.max_monthly_sgd'].value == 1839
    assert values['commute.max_minutes'].value == 30 and values['commute.max_minutes'].strength == 'hard'
    assert effective_cooking_minimum(state) == 'normal'
    assert state_identity(state) != state_identity(previous())
    assert values['cooking.required'].evidence_text == ENVELOPE
    assert message[slice(*values['cooking.required'].evidence_span)] == ENVELOPE
    assert values['cooking.required'].source_message_id == 'current'
    facts = {f.topic:f for f in project_user_choices((GOLD['previous_message'], message))}
    assert facts['cooking'].value == 'normal' and facts['cooking'].quote == ENVELOPE
    assert message[slice(*facts['cooking'].span)] == ENVELOPE
    assert facts['occupant_gender'].value == 'male'
    assert decision_evidence(room(description='只能小煮，不可炒菜'),state).automatic_route == 'excluded_known_conflict'
    assert decision_evidence(room(description='允许正常做饭'),state).automatic_route == 'eligible_for_measurement'


@pytest.mark.parametrize('message',[
    '实际入住的是弟弟，一个男生。他需要正常做饭',
    '实际入住的是朋友，一个男生。他需要正常做饭',
    '实际入住的是妹妹，一个女生。她需要正常做饭',
    '实际入住的是弟弟。弟弟需要正常做饭',
    '实际入住的是弟弟。需要正常做饭',
    '实际入住者需要正常做饭',
])
def test_actual_renter_proof_is_generic_not_a_relationship_or_pronoun_whitelist(message):
    assert quoted_cooking_minimum(message) == 'normal'
    fact = next(f for f in project_user_choices((message,)) if f.topic == 'cooking')
    assert message[slice(*fact.span)] == fact.quote


@pytest.mark.parametrize('message',[
    '他需要正常做饭', '我弟弟需要正常做饭', '朋友是男生。他需要正常做饭',
    '实际入住的是我。他需要正常做饭', '实际入住的是弟弟。我需要正常做饭',
    '实际入住的是弟弟。朋友也来探望。他需要正常做饭',
    '实际入住的是弟弟。哥哥也来探望。他需要正常做饭',
    '实际入住的是弟弟。哥哥是男生。他需要正常做饭',
    '实际入住的是妹妹，一个女生。他需要正常做饭',
    '实际入住的是弟弟，一个男生。她需要正常做饭',
    '实际入住的是弟弟。如果他需要正常做饭呢？',
    '如果合适，实际入住的是弟弟。他需要正常做饭',
    '可能实际入住的是弟弟。他需要正常做饭',
    '可能，实际入住的是弟弟。他需要正常做饭',
    '似乎，实际入住的是弟弟。他需要正常做饭',
    '听说，实际入住的是弟弟。他需要正常做饭',
    '实际入住的是弟弟。他可能需要正常做饭',
    '实际入住的是弟弟。可能，他需要正常做饭',
    '实际入住的是弟弟。他不需要正常做饭',
    '实际入住的是弟弟。他需要正常做饭吗？',
    '不是实际入住的是弟弟。他需要正常做饭',
    '以前实际入住的是弟弟。他需要正常做饭',
    '广告写，实际入住的是弟弟。他需要正常做饭',
    '广告说。实际入住的是弟弟。他需要正常做饭',
    '“实际入住的是弟弟。他需要正常做饭”',
    '实际入住的是弟弟。房东说，他需要正常做饭',
    '实际入住的是弟弟。实际入住的是我。他需要正常做饭',
])
def test_other_actor_source_hypothetical_ambiguous_or_negated_claims_cannot_supply_cooking_need(message):
    assert quoted_cooking_minimum(message) is None
    assert not any(f.topic=='cooking' and f.value=='normal' for f in project_user_choices((message,)))
    with pytest.raises(RentalNeedArgumentError,match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_minimum='normal').to_action(message)


def test_syntax_alone_is_not_authority_and_clipped_legacy_actor_has_no_minimum():
    assert affirmative_cooking_minimum('需要正常做饭') == 'normal'
    assert quoted_cooking_minimum('他需要正常做饭') is None
    from test_rental_progressive_contract import state
    legacy = state(('cooking.required',True,'hard','他需要正常做饭'))
    assert effective_cooking_minimum(legacy) is None


def test_same_true_downgrade_noop_and_clear_preserve_durable_minimum():
    full = ConversationTools(context(),message=GOLD['message'],message_id='full')
    full.execute(captured_step(GOLD['proposals'][1],'json').calls[0])
    prior = full.state
    message = '实际入住的是弟弟。他只需小煮即可'
    change = RentalNeedChanges(cooking_required=True,cooking_minimum='light',evidence_clauses={'cooking_minimum':1})
    action = change.to_action(message)
    assert action.operations[0].q == message
    tools = ConversationTools(ConversationContext(preferences=prior),message=message,message_id='light')
    with pytest.raises(ValueError,match='COOKING_MINIMUM_CHANGE_NOT_SAVED'):
        validate_cooking_transition(prior,prior,message)
    tools.execute(action)
    light = PreferenceState.model_validate_json(tools.state.model_dump_json())
    assert effective_cooking_minimum(light) == 'light'
    assert state_identity(light) != state_identity(prior)
    validate_cooking_transition(prior,light,message)
    assert decision_evidence(room(description='只能小煮'),light).automatic_route == 'eligible_for_measurement'
    repeat = ConversationTools(ConversationContext(preferences=light),message=message,message_id='repeat')
    repeat.execute(action)
    assert not repeat.patch.operations
    assert next(v for v in repeat.state.values if v.field.value=='cooking.required').source_message_id=='light'
    clear = ConversationTools(ConversationContext(preferences=light),message='取消做饭要求',message_id='clear')
    clear.execute(RentalNeedChanges(clear_fields=('cooking_minimum',)).to_action('取消做饭要求'))
    assert effective_cooking_minimum(clear.state) is None


def test_actor_envelope_has_existing_500_character_bound_and_exact_repeated_clause_scope():
    with pytest.raises(RentalNeedArgumentError,match='COOKING_ACTOR_EVIDENCE_TOO_LONG'):
        RentalNeedChanges(cooking_minimum='normal',evidence_clauses={'cooking_minimum':2}).to_action('实际入住的是弟弟。'+'x'*490+'。他需要正常做饭')
    message = '实际入住的是弟弟。他需要正常做饭。广告写，他需要正常做饭'
    with pytest.raises(RentalNeedArgumentError,match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_minimum='normal',evidence_clauses={'cooking_minimum':3}).to_action(message)


@pytest.mark.parametrize('message', [
    '实际入住的是弟弟。他需要正常做饭。更正，实际入住的是我，我不做饭',
    '实际入住的是弟弟。他需要正常做饭。实际入住的是我',
    '实际入住的是弟弟。他需要正常做饭。实际入住的是妹妹',
    '我需要正常做饭。实际入住的是弟弟',
    '实际入住的是弟弟。他需要正常做饭。实际入住的是我。实际入住的是弟弟',
])
def test_complete_current_actor_epoch_invalidates_stale_earlier_need_and_selected_envelope(message):
    assert quoted_cooking_minimum(message) is None
    assert not any(f.topic == 'cooking' and f.value == 'normal' for f in project_user_choices((message,)))
    index = 1 if message.startswith('实际入住') else 0
    with pytest.raises(RentalNeedArgumentError, match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_required=True, cooking_minimum='normal', evidence_clauses={'cooking_minimum':index}).to_action(message)


@pytest.mark.parametrize('tail', [
    '不是我住', '并非由我入住', '“实际入住的是我”', '如果实际入住的是我',
    '假设，实际入住的是我', '之前，实际入住的是我',
    '广告写，实际入住的是我', '房东说，实际入住的是我',
])
def test_nonactual_later_role_mention_does_not_replace_current_actual_renter(tail):
    message = '实际入住的是弟弟。他需要正常做饭。' + tail
    assert quoted_cooking_minimum(message) == 'normal'
    action = RentalNeedChanges(cooking_minimum='normal',evidence_clauses={'cooking_minimum':1}).to_action(message)
    assert action.operations[0].q == '实际入住的是弟弟。他需要正常做饭'


@pytest.mark.parametrize('message,index,expected', [
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我。我只需小煮即可',3,'light'),
    ('实际入住的是我。我需要正常做饭。实际入住的是弟弟。他只需小煮即可',3,'light'),
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我。我需要正常做饭',3,'normal'),
    ('我需要正常做饭。实际入住的是我',0,'normal'),
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是弟弟',1,'normal'),
])
def test_only_current_actor_need_enters_selected_and_durable_minimum(message,index,expected):
    assert quoted_cooking_minimum(message) == expected
    action = RentalNeedChanges(cooking_minimum=expected,evidence_clauses={'cooking_minimum':index}).to_action(message)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='actor-epoch')
    tools.execute(action)
    assert effective_cooking_minimum(PreferenceState.model_validate_json(tools.state.model_dump_json())) == expected
    facts = {f.topic:f for f in project_user_choices((message,))}
    assert facts['cooking'].value == expected


def test_cooking_none_projection_also_respects_the_current_actor_epoch():
    message = '实际入住的是我。我不做饭。实际入住的是弟弟。他需要正常做饭'
    facts = {f.topic:f for f in project_user_choices((message,))}
    assert facts['cooking'].value == 'normal'
    message = '实际入住的是弟弟。他需要正常做饭。实际入住的是我。我不做饭'
    facts = {f.topic:f for f in project_user_choices((message,))}
    assert facts['cooking'].value == 'none'


@pytest.mark.parametrize('tail', ['我可能不做饭', '我是否做饭还没决定', '我是否需要小煮还没决定', '我的预算可能调整',
    '做饭是否需要还没定', '是否做饭还没决定', '预算还不确定', '我入住时间还不确定'])
def test_role_replacement_is_affirmed_even_when_a_different_need_is_uncertain(tail):
    message = '实际入住的是弟弟。他需要正常做饭。实际入住的是我，' + tail
    assert quoted_cooking_minimum(message) is None
    with pytest.raises(RentalNeedArgumentError,match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_required=True,cooking_minimum='normal',evidence_clauses={'cooking_minimum':1}).to_action(message)
    from api.domain.renter_actor import DeclarationStatus, renter_declarations
    declarations = renter_declarations(message)
    assert declarations[-1].actor == '我' and declarations[-1].status == DeclarationStatus.AFFIRMED


@pytest.mark.parametrize('tail', ['我是否入住还没决定', '我可能不住', '可能', '是否属实还没确定'])
def test_true_actor_uncertainty_is_not_a_certain_replacement_or_old_actor_authority(tail):
    message = '实际入住的是弟弟。他需要正常做饭。实际入住的是我，' + tail
    from api.domain.renter_actor import DeclarationStatus, renter_declarations
    assert renter_declarations(message)[-1].status == DeclarationStatus.AMBIGUOUS
    assert quoted_cooking_minimum(message) is None


@pytest.mark.parametrize('tail', ['如果条件合适的话', '假设这样', '这是广告写的', '他说的例子', '“只是例子”'])
def test_postposed_conditional_source_or_quote_is_not_dropped_from_actor_scope(tail):
    message = '实际入住的是弟弟。他需要正常做饭。实际入住的是我，' + tail
    from api.domain.renter_actor import DeclarationStatus, renter_declarations
    assert renter_declarations(message)[-1].status == DeclarationStatus.NONACTUAL
    assert quoted_cooking_minimum(message) == 'normal'


def test_possibly_new_actor_is_ambiguous_but_uncertain_cooking_does_not_uncertain_actor():
    from api.domain.renter_actor import DeclarationStatus, renter_declarations
    uncertain_actor = '实际入住的是弟弟。他需要正常做饭。可能，实际入住的是我'
    assert renter_declarations(uncertain_actor)[-1].status == DeclarationStatus.AMBIGUOUS
    assert quoted_cooking_minimum(uncertain_actor) is None
    independent_need = '实际入住的是弟弟。他需要正常做饭。实际入住的是我，我是否做饭还没决定。我只需小煮即可'
    assert renter_declarations(independent_need)[-1].status == DeclarationStatus.AFFIRMED
    assert quoted_cooking_minimum(independent_need) == 'light'


@pytest.mark.parametrize('message,required,index', [
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我，我不做饭',True,1),
    ('实际入住的是弟弟。他不做饭。实际入住的是我，我需要正常做饭',False,1),
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我，我可能不做饭',True,1),
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我，我是否做饭还没决定',True,1),
])
@pytest.mark.parametrize('transport',['json','native'])
def test_boolean_only_public_transport_cannot_bypass_current_actor_into_accepted_state(message,required,index,transport):
    from api.llm.contracts import LLMRuntimeError
    changes={'cooking_required':required,'evidence_clauses':{'cooking_required':index}}
    tools=ConversationTools(ConversationContext(preferences=previous()),message=message,message_id='boolean-stale')
    with pytest.raises((RentalNeedArgumentError,LLMRuntimeError)):
        if transport=='json':
            call=ConversationWireStep.model_validate({'action':'tools','calls':[{'tool':'preferences.propose',**changes}]}).canonical(message).calls[0]
        else:
            raw={'tool_calls':[{'id':'boolean-only','function':{'name':'update_requirements','arguments':json.dumps(changes)}}]}
            call=native_step(GenerationResult(content=json.dumps(raw),model='offline',usage=GenerationUsage()),message=message)[0].calls[0]
        tools.execute(call)
    assert tools.state.model_dump()==previous().model_dump()
    assert not tools.patch.operations


@pytest.mark.parametrize('message,required,index,minimum', [
    ('实际入住的是弟弟。他需要正常做饭',True,1,'normal'),
    ('实际入住的是弟弟。他只需小煮即可',True,1,'light'),
    ('实际入住的是弟弟。他不做饭',False,1,None),
    ('实际入住的是弟弟。他不需要做饭',False,1,None),
    ('实际入住的是弟弟。他需要正常做饭。实际入住的是我，我不做饭',False,3,None),
    ('实际入住的是弟弟。他不做饭。实际入住的是我，我需要正常做饭',True,3,'normal'),
    ('我不需要做饭',False,0,None), ('不用做饭',False,0,None),
    ('我需要正常做饭',True,0,'normal'), ('也可以接受不做饭',False,0,None),
    ('I do not cook',False,0,None), ('I need normal cooking',True,0,'normal'),
])
def test_boolean_only_values_use_same_actor_proof_and_original_envelope_without_minimum_argument(message,required,index,minimum):
    action=RentalNeedChanges(cooking_required=required,evidence_clauses={'cooking_required':index}).to_action(message)
    op,=action.operations
    assert op.v is required and op.q in message
    if message.startswith('实际入住的是弟弟') and index==1:
        assert op.q==message
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='boolean-current')
    tools.execute(action)
    state=PreferenceState.model_validate_json(tools.state.model_dump_json())
    value,=state.values
    assert value.value is required and value.source_message_id=='boolean-current'
    assert message[slice(*value.evidence_span)]==op.q
    assert effective_cooking_minimum(state)==minimum


@pytest.mark.parametrize('message,required', [
    ('他不做饭',False), ('他需要做饭',True), ('广告说不做饭',False),
    ('如果我不做饭',False), ('我是否做饭还没决定',False),
    ('我可能不做饭',False), ('我不做饭',True), ('我需要正常做饭',False),
])
def test_boolean_only_polarity_source_or_uncertainty_cannot_grant_cooking_authority(message,required):
    with pytest.raises(RentalNeedArgumentError,match='COOKING_REQUIRED_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_required=required,evidence_clauses={'cooking_required':0}).to_action(message)
