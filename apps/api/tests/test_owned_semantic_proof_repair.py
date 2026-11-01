"""Independent frozen SYS01-08 semantic scope, not business completion."""
import pytest
from test_shared_room_boolean_evidence import write

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_followthrough import valid_resume_quote
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.rental_user_choices import project_user_choices
from api.services.conversation_tools import ConversationTools

ACTUAL_CASES = [{'name': 'G-T3', 'message': '资料一起补上：我是马来西亚华人女生，EP，在办公室工作，实际只有我一个人。我要自己用一间房，普通房或主人房都能看，房租每月最多1500，水电等另算。可以跟屋主住，共用浴室也行；不抽烟、没宠物、不煮饭、不带访客。现在请找两个不同的适用房间，按2026年11月5日早上8点25分出发到Punggol地铁站的公共交通统一比较，不是保证到公司时间。', 'changes': {'pets': '没宠物', 'profile': 'professional', 'occupants': 1, 'rental_mode': 'shared', 'room_privacy': 'private_room', 'visitors_policy': 'not_required', 'cooking_required': False, 'evidence_clauses': {'pets': 10, 'profile': 2, 'occupants': 3, 'rental_mode': 4, 'room_privacy': 4, 'visitors_policy': 10, 'cooking_required': 10, 'budget_ceiling_sgd': 6, 'private_bathroom_required': 9, 'utilities_included_required': 7, 'landlord_cohabitation_accepted': 8}, 'budget_ceiling_sgd': 1500, 'context_clause_indices': [0, 1, 2, 5, 10, 13], 'private_bathroom_required': False, 'utilities_included_required': False, 'landlord_cohabitation_accepted': True}}, {'name': 'H-T3', 'message': '爸爸确认了，现在可以查。他是新加坡华人男生、公民，做日间办公室工作，一人住一间，不要跟陌生人同房。每月房租上限1250，水电另外列；能接受屋主同住和共用浴室，没有宠物，不吸烟、不做饭、也不带访客。请给他两处不同的适用选择，统一用2026年11月5日9点05分出发到Woodlands地铁站的公共交通作参考。', 'changes': {'pets': '没有宠物', 'profile': 'professional', 'occupants': 1, 'rental_mode': 'shared', 'commute_mode': 'public_transport', 'room_privacy': 'private_room', 'visitors_policy': 'not_required', 'cooking_required': False, 'evidence_clauses': {'pets': 9, 'profile': 3, 'occupants': 4, 'rental_mode': 4, 'commute_mode': 12, 'room_privacy': 4, 'visitors_policy': 10, 'cooking_required': 10, 'budget_ceiling_sgd': 6, 'commute_time_window': 12, 'frequent_destination': 12, 'commute_time_semantics': 12, 'private_bathroom_required': 8, 'utilities_included_required': 7, 'landlord_cohabitation_accepted': 8}, 'budget_ceiling_sgd': 1250, 'commute_time_window': {'start': '2026-11-05T09:05:00+08:00', 'timezone': 'Asia/Singapore'}, 'resume_search_quote': '现在可以查', 'frequent_destination': 'Woodlands地铁站', 'commute_time_semantics': 'depart_at', 'context_clause_indices': [2, 3, 7, 10], 'private_bathroom_required': False, 'utilities_included_required': False, 'landlord_cohabitation_accepted': True}}]

@pytest.mark.parametrize('case',ACTUAL_CASES,ids=lambda c:c['name'])
def test_original_actual_changes_same_writer_and_exact_quotes(case):
    message=case['message']
    actor_context = None
    owned_context = None
    if case['name'] == 'H-T3':
        # SYS02 explicitly requires the actual preceding same-task reports.
        from test_owned_renter_context import H1, IDENTITY

        from api.domain.renter_actor import bind_renter_actor_context
        owned_context = IDENTITY
        reports = (H1, '爸爸每月租金最多1250，水电杂费另计，不是每人1250。', message)
        actor_context = bind_renter_actor_context(reports=reports, current_message=message, owned_context=owned_context)
    call=RentalNeedChanges.model_validate(case['changes']).to_action(message,
        actor_context=actor_context, owned_context=owned_context)
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='current')
    if actor_context is None:
        tools.execute(call)
        state = tools.state
    else:
        # Same canonical core writer; service bind integration is root-owned.
        from api.domain.preferences import apply_preference_patch
        patch, profile = tools.proposed_patch(call)
        state = apply_preference_patch(tools.original, patch, client_message_id='current',
            user_message=message, proposed_profile=profile, strict_proposal=True,
            actor_context=actor_context, owned_context=owned_context).state
    values={v.field.value:v for v in state.values}
    expected={'household.occupants':1,'household.pets':'none','cooking.required':False,
        'policy.visitors':'not_required','private_bathroom.required':False,
        'utilities_included.required':False,'landlord_resident.accepted':True}
    assert state.profile=='professional'
    for field,value in expected.items():assert values[field].value==value
    for value in values.values():assert message[slice(*value.evidence_span)]==value.evidence_text
    assert 'building_type'not in values and 'age'not in values


def test_unknown_sibling_keeps_only_supported_current_signed_facts():
    message='我自己现在不养宠物、花色随缘、不煮饭、不带访客。'
    call=RentalNeedChanges(pets='none',cooking_required=False,visitors_policy='not_required',
        evidence_clauses={'pets':0,'cooking_required':0,'visitors_policy':0}).to_action(message)
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,message_id='current')
    tools.execute(call)
    assert {v.field.value:v.value for v in tools.state.values}=={'household.pets':'none','cooking.required':False,'policy.visitors':'not_required'}
    assert {f.topic for f in project_user_choices((message,))}=={'pets','cooking','visitors'}

@pytest.mark.parametrize('message',[
    '广告说：“不养宠物、不煮饭、不带访客，在办公室工作，共用浴室也行，水电等另算”。',
    '假如爸爸不养宠物、不煮饭、不带访客，在办公室工作，共用浴室也行，水电等另算，那会怎样？',
    '朋友说他不养宠物、不煮饭；我没有确认自己的习惯。'])
def test_parent_provenance_not_lost_by_conjunction(message):
    assert not project_user_choices((message,))
    with pytest.raises(ValueError):RentalNeedChanges(cooking_required=False).to_action(message)

@pytest.mark.parametrize('message,field',[
    ('共用浴室也行','private_bathroom.required'),
    ('我能接受共用浴室','private_bathroom.required'),
    ('水电等另算','utilities_included.required'),
    ('水电另外列','utilities_included.required')])
def test_explicit_acceptable_or_separate_scope_false_only(message,field):
    assert write(message,field,False).values[0].value is False
    with pytest.raises(ValueError):write(message,field,True)

@pytest.mark.parametrize('message',[
    '浴室怎样还不知道，水电是否包含也不知道。',
    '广告说共用浴室也行，水电等另算。',
    '假如共用浴室也行，水电等另算呢？'])
def test_unknown_and_noncurrent_room_fact_grants_neither_polarity(message):
    for field in ['private_bathroom.required','utilities_included.required']:
        for value in [True,False]:
            with pytest.raises(ValueError):write(message,field,value)


def test_topic_conflict_is_not_skipped_as_unknown():
    with pytest.raises(ValueError):
        RentalNeedChanges(cooking_required=False,evidence_clauses={'cooking_required':0}).to_action('我不煮饭、需要小煮。')


def test_actual_owned_permission_resumes_without_assuming_old_pause():
    message=ACTUAL_CASES[1]['message']
    assert valid_resume_quote('现在可以查',message)

@pytest.mark.parametrize('message',[
    '广告说“现在可以查”，我仍然先不要查。',
    '如果爸爸说“现在可以查”呢？现在还没有确认。',
    '爸爸没有同意现在可以查。'])
def test_noncurrent_or_denied_permission_cannot_resume(message):
    assert not valid_resume_quote('现在可以查',message)
