"""Retained natural7 first-rejected arguments, no model/provider calls."""
import json
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest
from pydantic import ValidationError

from api.domain.conversation_agent import ConversationContext
from api.domain.cooking_need import effective_cooking_minimum, quoted_cooking_minimum
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import (
    FIELDS,
    STRENGTH_FIELDS,
    VALUE_ARGUMENTS,
    ConversationWireStep,
    EvidenceFieldName,
    FieldName,
    RentalNeedArgumentError,
    RentalNeedChanges,
)
from api.domain.rental_user_choices import project_user_choices
from api.llm.contracts import GenerationResult, GenerationUsage
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import json_step, native_step

GOLD = json.loads((Path(__file__).parent/'fixtures/rental_natural_arguments_gold.json').read_text())


def captured_step(name, transport):
    case = GOLD[name]
    if transport == 'json':
        generated = SimpleNamespace(value=ConversationWireStep.model_validate(case['proposal']), generation=None)
        return json_step(generated, message=case['message'], preference_state=PreferenceState())
    names = {'preferences.propose':'update_requirements', 'listings.search':'search_listings'}
    raw = {'tool_calls':[{'id':f'captured-{i}', 'function':{
        'name':names[call['tool']], 'arguments':json.dumps({k:v for k,v in call.items() if k != 'tool'})}}
        for i,call in enumerate(case['proposal']['calls'])]}
    return native_step(GenerationResult(content=json.dumps(raw), model='captured-not-live', usage=GenerationUsage()),
        message=case['message'], preference_state=PreferenceState())[0]


def test_registry_closes_all_supported_values_and_strengths_without_admitting_controls():
    assert get_args(FieldName) == tuple(FIELDS)
    assert set(get_args(EvidenceFieldName)) == set(VALUE_ARGUMENTS) | set(STRENGTH_FIELDS)
    assert set(VALUE_ARGUMENTS) == set(FIELDS) | {'profile'}
    assert all(name in RentalNeedChanges.model_fields for name in get_args(EvidenceFieldName))
    for key in ('save_only_quote', 'reset_search', 'unknown', 'destination.school'):
        with pytest.raises(ValidationError):
            RentalNeedChanges(evidence_clauses={key:0})
    for key in VALUE_ARGUMENTS:
        with pytest.raises(RentalNeedArgumentError, match='EVIDENCE_REQUIRES_A_VALUE'):
            RentalNeedChanges(evidence_clauses={key:0}).to_action('我是学生')


@pytest.mark.parametrize('transport', ['json','native'])
@pytest.mark.parametrize('name', ['intro','habits'])
def test_actual_first_rejected_arguments_apply_atomically_with_original_spans(name, transport):
    message = GOLD[name]['message']
    step = captured_step(name, transport)
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message, message_id='captured')
    tools.execute(step.calls[0])
    values = {v.field.value:v for v in tools.state.values}
    if name == 'intro':
        assert tools.state.profile == 'student'
        assert {k:v.value for k,v in values.items()} == {'destination.school':'NUS','rental_mode':'shared'}
        assert values['destination.school'].evidence_text == '我是 NUS 学生'
        assert values['rental_mode'].evidence_text == '想找合租'
    else:
        assert values['household.occupants'].value == 1
        assert values['household.pets'].value == 'none'
        assert values['policy.visitors'].value == 'not_required'
        assert values['landlord_resident.accepted'].value is False
        assert effective_cooking_minimum(tools.state) == 'light'
        assert values['cooking.required'].evidence_text == '平时需要小煮'
        assert {n.quote for n in tools.notes.values()} == {'男生','不抽烟'}
        facts = {f.topic:f for f in project_user_choices((message,))}
        assert facts['occupant_gender'].value == 'male'
        assert facts['smoking'].value == 'no_smoking'
        assert facts['cooking'].value == 'light'
    for value in values.values():
        assert value.source_message_id == 'captured'
        assert message[slice(*value.evidence_span)] == value.evidence_text


@pytest.mark.parametrize('message,index', [
    ('我是学生，想找合租',1), ('我不是学生',0), ('如果我是学生呢？',0),
    ('广告写，我是学生',1), ('“我是学生”',0), ('我是上班族',0),
    ('广告写，我是学生。我是学生',1),
])
def test_profile_clause_is_semantic_current_owned_evidence(message, index):
    with pytest.raises(RentalNeedArgumentError, match='PROFILE_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(profile='student', evidence_clauses={'profile':index}).to_action(message)


@pytest.mark.parametrize('index', [True,'0',-1,100])
def test_profile_evidence_keeps_strict_closed_indices(index):
    with pytest.raises(ValidationError):
        RentalNeedChanges(profile='student', evidence_clauses={'profile':index})


def test_profile_out_of_range_long_and_sparse_contracts():
    with pytest.raises(ValueError, match='CLAUSE_REFERENCE_OUT_OF_RANGE'):
        RentalNeedChanges(profile='student', evidence_clauses={'profile':1}).to_action('我是学生')
    message = '我是学生。' + '其他信息。'*120
    with pytest.raises(ValueError, match='LONG_MESSAGE_REQUIRES_FIELD_EVIDENCE'):
        RentalNeedChanges(profile='student').to_action(message)
    assert RentalNeedChanges(profile='student', evidence_clauses={'profile':0}).to_action(message).profile == 'student'
    assert not RentalNeedChanges().to_action('只是问一下学生房源').operations


@pytest.mark.parametrize('quote', ['平时需要小煮','我需要小煮','我们平时需要简单煮','需要能小煮','小煮就够'])
def test_same_affirmative_cooking_grammar_drives_literal_and_owned_choice(quote):
    assert quoted_cooking_minimum(quote) == 'light'
    assert next(f.value for f in project_user_choices((quote,)) if f.topic == 'cooking') == 'light'


@pytest.mark.parametrize('message,index', [
    ('广告写需要小煮',0), ('广告写，平时需要小煮',1), ('“平时需要小煮”',0),
    ('如果平时需要小煮呢？',0), ('不需要小煮',0), ('平时需要小煮吗？',0),
    ('房间小一点就够',0), ('月租小煮价格1500',0), ('平时需要小煮，必须炒菜',None),
    ('平时需要小煮。广告写，平时需要小煮',2),
])
def test_cooking_need_does_not_gain_authority_from_quotes_hypotheticals_or_keywords(message, index):
    kwargs = {} if index is None else {'evidence_clauses':{'cooking_minimum':index}}
    with pytest.raises(RentalNeedArgumentError, match='COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(cooking_required=True, cooking_minimum='light', **kwargs).to_action(message)


@pytest.mark.parametrize('report', [
    '就我自己住，男生', '目前我自己住，男生', '只有我独住，男生',
])
def test_self_residential_actor_anchors_gender_apposition_with_joint_original_span(report):
    fact, = project_user_choices((report,))
    assert fact.topic == 'occupant_gender' and fact.value == 'male'
    assert fact.quote == report and report[slice(*fact.span)] == report


@pytest.mark.parametrize('report', [
    '不是就我自己住，男生', '如果就我自己住，男生', '就我自己住，男生？',
    '广告写，就我自己住，男生', '“就我自己住，男生”', '可能就我自己住，男生',
    '不确定就我自己住，男生', '朋友自己住，男生', '室友自己住，男生',
    '我和室友住，男生', '我自己住，室友是男生', '房间自己住，男生',
])
def test_gender_apposition_never_invents_or_switches_the_actual_self_actor(report):
    assert not any(f.topic == 'occupant_gender' for f in project_user_choices((report,)))



def test_cooking_minimum_keeps_its_existing_permission_evidence_alias():
    action = RentalNeedChanges(cooking_minimum='light', evidence_clauses={'cooking_required':0}).to_action('平时需要小煮')
    assert len(action.operations) == 1
    assert action.operations[0].f.value == 'cooking.required'
    assert action.operations[0].v is True and action.operations[0].q == '平时需要小煮'


@pytest.mark.parametrize('message', [
    '我朋友是学生，我是上班族', '他是学生', '可能我是学生', '也许我是学生',
    '我可能是学生', '我以前是学生', '我不是学生', '我想找学生房',
    '我是上班族但朋友是学生', '我朋友是学生', '室友是学生',
    '我是学生的朋友', 'I might be a student', 'he is a student',
    'I am a professional but my friend is a student',
])
def test_profile_status_is_bound_to_actual_self_or_renter_not_other_person_or_uncertainty(message):
    with pytest.raises(RentalNeedArgumentError, match='PROFILE_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(profile='student', evidence_clauses={'profile':0}).to_action(message)


@pytest.mark.parametrize('message,profile', [
    ('我是 NUS 学生', 'student'), ('本人是一名留学生', 'student'),
    ('实际入住人是NUS学生', 'student'), ('入住者目前是学生', 'student'),
    ('I am a student at NUS', 'student'), ('the actual renter is a student', 'student'),
    ('我是上班族', 'professional'), ('我目前在公司工作', 'professional'),
    ('I am a working professional', 'professional'), ('我们是一家三口', 'family'),
    ('一家三口想整租两房', 'family'), ('普通需求', 'general'),
])
def test_profile_current_status_grammar_keeps_actual_renter_assertions(message, profile):
    assert RentalNeedChanges(profile=profile, evidence_clauses={'profile':0}).to_action(message).profile == profile


@pytest.mark.parametrize('message', ['可能，我是学生', '也许，我是学生', 'not sure, I am a student'])
def test_profile_selector_cannot_strip_uncertainty_lead_in(message):
    with pytest.raises(RentalNeedArgumentError, match='PROFILE_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(profile='student', evidence_clauses={'profile':1}).to_action(message)


@pytest.mark.parametrize('message', [
    'Family of three, whole two-bedroom home in Bishan, maximum S$4700, moving in next February.',
    '一家四口整租三房，最多5300', '一家三口', 'Family of 4', 'a family of five',
    '我们是一家四口', 'we are a family of three', 'Family of three looking for a whole home',
])
def test_actual_counted_family_declaration_supports_shorthand_and_housing_predicates(message):
    assert RentalNeedChanges(profile='family', evidence_clauses={'profile':0}).to_action(message).profile == 'family'


@pytest.mark.parametrize('message,index', [
    ('朋友一家四口整租三房',0), ('他们一家四口整租三房',0),
    ("my friend's family of three",0), ('his family of three',0),
    ('广告写，一家四口整租三房',1), ('广告写，Family of three',1),
    ('“一家四口整租三房”',0), ('如果一家四口整租三房',0),
    ('可能一家四口整租三房',0), ('Maybe family of three',0),
    ('Family of three?',0), ('一家四口整租三房吗？',0),
])
def test_counted_family_subject_does_not_import_thirdparty_or_source_households(message, index):
    with pytest.raises(RentalNeedArgumentError, match='PROFILE_REQUIRES_CURRENT_LITERAL'):
        RentalNeedChanges(profile='family', evidence_clauses={'profile':index}).to_action(message)
