import pytest

from api.domain.consultation_context import consultation_packet
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import (
    PreferenceOperation,
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
    apply_preference_patch,
    room_requirement_literal,
)
from api.domain.requirement_semantics import (
    flexible_residence,
    non_residential_reference,
)
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    recover_model_preferences,
)
from api.services.rental_fallback import evidence_only_preference_fallback


@pytest.mark.parametrize('text,value,nonresidential', [
    ('我在one-north上班', 'north', True),
    ('我在one-north上班', 'one-north', True),
    ('I work in one-north', 'north', True),
    ('我想住在north', 'north', False),
    ('I want to live in one-north', 'one-north', False),
    ('我想在Bishan租房', 'Bishan', False),
    ('我在Bishan上班', 'Bishan', True),
    ('我想住在Bishan，也在Bishan上班', 'Bishan', False),
    ('地点不一定非在one-north', 'one-north', True),
])
def test_entity_roles_use_full_names_and_current_message(text, value, nonresidential):
    assert non_residential_reference(text, value) is nonresidential


@pytest.mark.parametrize('quote,result', [
    ('不想跟房东一起住', False), ('不希望与屋主同住', False),
    ("I don't want to live with a landlord", False),
    ('不介意跟房东一起住', True), ('接受屋主同住', True),
    ('是否跟房东住还没决定', None),
])
def test_negative_landlord_preference_is_not_ambiguous(quote,result):
    assert room_requirement_literal(F.LANDLORD_RESIDENT_ACCEPTED, quote) is result


@pytest.mark.parametrize('quote,expected', [
    ('地点不一定非在one-north', True), ('区域不限', True),
    ('工作地点不一定在one-north', False), ('不一定能租到', False),
])
def test_flexibility_requires_residential_scope_not_general_uncertainty(quote,expected):
    assert flexible_residence(quote) is expected


def test_first_failure_has_consistent_grounded_semantics_in_fallback():
    message='我和女朋友想租一间主人房，11月中旬入住，先租一年。两个人总预算1800新币，最好包水电。我平时一周去 one-north 上班四天，希望单程大概35分钟以内；周末喜欢跑步，附近有公园会加分。我们会做饭，不想跟房东一起住。地点不一定非在 one-north，符合通勤就行。'
    fallback=evidence_only_preference_fallback(message=message,client_message_id='m',state=PreferenceState())
    state=apply_preference_patch(PreferenceState(),fallback.patch,client_message_id='m',user_message=message,proposed_profile=fallback.profile).state
    fields={v.field:v for v in state.values}
    assert F.LOCATION_AREA not in fields
    assert fields[F.DESTINATION_WORKPLACE].value=='one-north'
    assert fields[F.LANDLORD_RESIDENT_ACCEPTED].value is False
    assert fields[F.BUDGET_MAX_MONTHLY_SGD].strength==fields[F.TWO_OCCUPANT_BUDGET].strength=='soft'
    assert fields[F.UTILITIES_INCLUDED_REQUIRED].strength=='soft'
    assert F.COMMUTE_FREQUENCY in fields
    assert fields[F.COMMUTE_MAX_MINUTES].value==35
    assert F.DESTINATION_FREQUENT not in fields
    assert F.MOVE_IN_DATE_RANGE not in fields
    assert any(a.field==F.LOCATION_AREA and a.status=='flexible' for a in state.consultation.acknowledgements)
    assert not state.pending_clarifications
    details=consultation_packet(message).unprojected_details
    assert any('主人房' in d for d in details) and any('中旬' in d for d in details)


def test_model_cannot_reintroduce_partial_destination_or_unconfirmed_day_boundaries():
    text='我在one-north上班，11月中旬入住'
    for field,value,quote,reason in [
        (F.LOCATION_AREA,'north','north','destination_reference_not_residence'),
        (F.MOVE_IN_DATE_RANGE,{'earliest':'2026-11-15','latest':'2026-11-21'},'11月中旬入住','unconfirmed_date_boundaries'),
    ]:
        patch=PreferencePatch(base_revision=0,operations=(PreferenceOperation(op='set',field=field,value=value,strength='hard',source_message_id='m',evidence_text=quote),))
        with pytest.raises(PreferencePatchError) as error:
            apply_preference_patch(PreferenceState(),patch,client_message_id='m',user_message=text,proposed_profile=None)
        assert error.value.issue['reason']==reason
        out,_=recover_model_preferences(RentalPatchModelOutput(reply='ok',patch=patch),state=PreferenceState(),message=text,client_message_id='m')
        assert not any(op.field==field for op in out.patch.operations)
        assert not any(p.field==field for p in out.patch.clarifications)


def _apply_fallback(state, message, mid):
    f=evidence_only_preference_fallback(message=message,client_message_id=mid,state=state)
    return apply_preference_patch(state,f.patch,client_message_id=mid,user_message=message,proposed_profile=f.profile).state


def test_total_budget_correction_updates_both_linked_prices_without_stale_cap():
    state=_apply_fallback(PreferenceState(),'两个人总预算1800','first')
    state=_apply_fallback(state,'总预算改成最多2000，其他不变','second')
    values={v.field:v for v in state.values}
    assert values[F.BUDGET_MAX_MONTHLY_SGD].value==values[F.TWO_OCCUPANT_BUDGET].value==2000
    assert values[F.BUDGET_MAX_MONTHLY_SGD].strength==values[F.TWO_OCCUPANT_BUDGET].strength=='hard'


def test_separately_quoted_single_and_double_budgets_are_not_synchronized():
    text='单人预算1500，双人上限1800'
    patch=PreferencePatch(base_revision=0,operations=(
        PreferenceOperation(op='set',field=F.BUDGET_MAX_MONTHLY_SGD,value=1500,strength='soft',source_message_id='a',evidence_text='单人预算1500'),
        PreferenceOperation(op='set',field=F.TWO_OCCUPANT_BUDGET,value=1800,strength='hard',source_message_id='a',evidence_text='双人上限1800'),
    ))
    state=apply_preference_patch(PreferenceState(),patch,client_message_id='a',user_message=text,proposed_profile=None).state
    state=_apply_fallback(state,'预算改到1600','b')
    assert next(v.value for v in state.values if v.field==F.TWO_OCCUPANT_BUDGET)==1800


def test_explicit_residential_flexibility_removes_old_hard_area():
    state=_apply_fallback(PreferenceState(),'想住在Toa Payoh','a')
    assert any(v.field==F.LOCATION_AREA for v in state.values)
    state=_apply_fallback(state,'地点不一定非在Toa Payoh，符合通勤就行','b')
    assert not any(v.field==F.LOCATION_AREA for v in state.values)
    assert any(a.field==F.LOCATION_AREA and a.status=='flexible' for a in state.consultation.acknowledgements)


def test_changing_precise_date_to_approximate_does_not_keep_old_cutoff():
    text='11月10日入住'
    patch=PreferencePatch(base_revision=0,operations=(PreferenceOperation(op='set',field=F.MOVE_IN_DATE_RANGE,value={'earliest':'2026-11-10'},strength='hard',source_message_id='a',evidence_text=text),))
    state=apply_preference_patch(PreferenceState(),patch,client_message_id='a',user_message=text,proposed_profile=None).state
    state=_apply_fallback(state,'改到11月中旬','b')
    assert not any(v.field==F.MOVE_IN_DATE_RANGE for v in state.values)
    assert any('中旬' in d for d in consultation_packet('改到11月中旬').unprojected_details)


def test_frequency_recovery_preserves_the_period_not_only_number_of_days():
    text='我一周去one-north上班四天'
    patch=PreferencePatch(base_revision=0,operations=(PreferenceOperation(op='set',field=F.COMMUTE_FREQUENCY,value='四天',strength='hard',source_message_id='a',evidence_text=text),))
    out,issues=recover_model_preferences(RentalPatchModelOutput(reply='ok',patch=patch),state=PreferenceState(),message=text,client_message_id='a')
    assert any(x['reason']=='ungrounded_frequency_period' for x in issues)
    frequency=next(op.value for op in out.patch.operations if op.field==F.COMMUTE_FREQUENCY)
    assert frequency == '4/week'
    assert '一周' in next(op.evidence_text for op in out.patch.operations if op.field == F.COMMUTE_FREQUENCY)


def test_domain_rejects_two_strengths_for_one_total_budget_even_without_recovery():
    message='两个人总预算1800'
    patch=PreferencePatch(base_revision=0,operations=tuple(PreferenceOperation(op='set',field=f,value=1800,strength=strength,source_message_id='m',evidence_text=message) for f,strength in [(F.BUDGET_MAX_MONTHLY_SGD,'soft'),(F.TWO_OCCUPANT_BUDGET,'hard')]))
    with pytest.raises(PreferencePatchError) as error:
        apply_preference_patch(PreferenceState(),patch,client_message_id='m',user_message=message,proposed_profile=None)
    assert error.value.issue['reason']=='inconsistent_total_budget'


def test_cancel_total_budget_clears_both_linked_caps():
    state=_apply_fallback(PreferenceState(),'两个人总预算1800','a')
    state=_apply_fallback(state,'预算不限','b')
    assert not any(v.field in {F.BUDGET_MAX_MONTHLY_SGD,F.TWO_OCCUPANT_BUDGET} for v in state.values)


def test_one_total_budget_has_one_screening_dimension_and_one_display_card():
    from api.domain.rental_advisor import requirement_summary
    from api.services.rental_preferences import project_constraints
    from api.services.rental_search import search_request_for_preferences
    state=_apply_fallback(PreferenceState(),'两个人总预算1800，最好包水电','a')
    request=search_request_for_preferences(state)
    price=[c for c in request.criteria if 'rent_sgd' in c.type]
    assert len(price)==1 and price[0].type=='maximum_two_occupant_monthly_rent_sgd' and price[0].kind=='SOFT'
    assert len([c for c in project_constraints(state) if c['kind']=='budget'])==1
    reply=requirement_summary(state,message='中文')
    assert reply.count('1800')==1 and '左右' in reply
    assert '必须' not in reply and '优先考虑' in reply


@pytest.mark.parametrize('message,has_must', [('最好包水电',False),('必须包水电',True)])
def test_boolean_chat_and_cards_have_the_same_strength(message,has_must):
    from api.domain.rental_advisor import requirement_summary
    from api.services.rental_preferences import project_constraints
    state=_apply_fallback(PreferenceState(),message,'a')
    chat=requirement_summary(state,message='中文')
    cards=project_constraints(state)
    assert ('必须' in chat) is has_must
    assert ('必须' in cards[0]['value']) is has_must
    assert cards[0]['value'] in chat
    assert '水电网' not in chat


@pytest.mark.parametrize('quote,valid', [
    ('符合通勤就行', False), ('我去one-north上班', False),
    ('最好靠近地铁，站点还没决定', True), ('MRT station undecided', True),
])
def test_rail_clarification_requires_rail_topic_not_generic_commute(quote, valid):
    from api.domain.preferences import PreferenceClarification
    patch = PreferencePatch(base_revision=0, clarifications=(PreferenceClarification(
        field=F.TRANSIT_MRT, evidence_text=quote, source_message_id='m', reason='待明确',
    ),))
    if valid:
        assert apply_preference_patch(PreferenceState(), patch, client_message_id='m', user_message=quote, proposed_profile=None).state.pending_clarifications
    else:
        with pytest.raises(PreferencePatchError) as error:
            apply_preference_patch(PreferenceState(), patch, client_message_id='m', user_message=quote, proposed_profile=None)
        assert error.value.issue['reason'] == 'ungrounded_clarification_topic'
        out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
        assert all(item.field != F.TRANSIT_MRT for item in out.patch.clarifications)
        assert any(x['reason'] == 'ungrounded_clarification_topic' for x in issues)


def test_recovered_requirements_allow_only_labelled_preview_not_winner():
    from test_rental_advisor_dialogues import complete, inventory

    from api.domain.selection_advice import selection_advice
    from api.services.rental_advisor import choose_decision
    result = inventory('primary', 'pending')
    state = complete()
    decision = choose_decision(state, '租独立普通房，NUS，预算1500左右，一个人住', result, extraction_status='rules', previous_state=PreferenceState())
    assert decision.action == 'preview' and len(decision.candidate_ids) == 2
    assert '不代表已经符合全部要求' in decision.summary
    assert 'EXTRACTION_REQUIRES_VERIFICATION' in decision.reason_codes
    advice = selection_advice(result=result, action=decision.action, displayed_ids=decision.candidate_ids)
    assert advice.status == 'withheld'
    assert choose_decision(state, '谢谢', result, extraction_status='unparsed').action == 'advise'


def test_unresolved_user_requirements_still_block_automatic_previews():
    from test_rental_advisor_dialogues import inventory, parse

    from api.services.rental_advisor import choose_decision
    decision = choose_decision(parse('NUS'), '谢谢', inventory('primary'), extraction_status='rules')
    assert decision.action == 'ask' and not decision.candidate_ids and len(decision.questions) == 1


def test_master_room_and_park_detail_are_unscreened_not_a_formal_match():
    from test_rental_advisor_dialogues import complete, inventory

    from api.services.rental_advisor import choose_decision
    text = '主人房，附近有公园会加分'
    decision = choose_decision(complete(), text, inventory('primary'))
    assert decision.action == 'preview' and decision.candidate_ids
    assert '主人房' in decision.summary and '公园' in decision.summary and '尚未自动筛选或核实' in decision.summary
    packet = consultation_packet('不再要求公园', [{'role':'user','content':text}])
    assert not any('公园' in detail for detail in packet.unprojected_details)


def test_genuine_landlord_uncertainty_has_specific_question():
    from test_rental_advisor_dialogues import complete, inventory

    from api.services.rental_advisor import choose_decision
    state = _apply_fallback(complete(), '是否跟房东住还没决定', 'm')
    decision = choose_decision(state, '是否跟房东住还没决定', inventory('pending'))
    assert decision.action == 'ask' and len(decision.questions) == 1
    assert '屋主同住' in decision.questions[0].question


def test_unstated_transport_mode_is_not_persisted_as_a_user_choice():
    quote = '希望单程大概35分钟以内'
    patch = PreferencePatch(base_revision=0, operations=(PreferenceOperation(
        op='set', field=F.COMMUTE_MODE, value='public_transport', strength='hard',
        source_message_id='m', evidence_text=quote,
    ),))
    with pytest.raises(PreferencePatchError) as error:
        apply_preference_patch(PreferenceState(), patch, client_message_id='m', user_message=quote, proposed_profile=None)
    assert error.value.issue['reason'] == 'ungrounded_commute_mode'
    out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
    assert all(item.field != F.COMMUTE_MODE for item in out.patch.operations)
    assert all(item.field != F.COMMUTE_MODE for item in out.patch.clarifications)
    assert any(x['reason'] == 'ungrounded_commute_mode' for x in issues)


def test_first_submit_journey_regressions_do_not_repeat_settled_questions():
    state = _apply_fallback(PreferenceState(), '我们情侣租独立房间，两个人总预算2000左右，区域不限，租一年，能做饭是必须的，水电最好包含。', 'a')
    state = _apply_fallback(state, '两个人总预算改为最多2100，其他要求保留。', 'b')
    assert not state.pending_clarifications
    assert next(v.value for v in state.values if v.field == F.HOUSEHOLD_OCCUPANTS) == 2
    assert room_requirement_literal(F.LANDLORD_RESIDENT_ACCEPTED, '不能跟屋主同住') is False
    out = evidence_only_preference_fallback(message='坐地铁大概40分钟以内就行', client_message_id='c', state=state)
    assert all(c.field != F.TRANSIT_MRT for c in out.patch.clarifications)
    assert all(c.field != F.TRANSIT_MRT for c in out.patch.operations)


def test_no_commute_time_requirement_does_not_create_an_ambiguity():
    state = _apply_fallback(PreferenceState(), '没有通勤时间要求', 'm')
    assert not state.pending_clarifications
    assert all(v.field != F.COMMUTE_MAX_MINUTES for v in state.values)


@pytest.mark.parametrize('field,quote', [
    (F.COMMUTE_TIME_SEMANTICS, '希望单程大概35分钟以内'),
    (F.COMMUTE_TIME_WINDOW, '一周去办公室四天'),
    (F.COMMUTE_MODE, '希望单程大概35分钟以内'),
    (F.LEASE_TERM, '12月初入住'),
])
def test_optional_route_inputs_and_month_are_not_invented_ambiguities(field, quote):
    from api.domain.preferences import PreferenceClarification
    patch = PreferencePatch(base_revision=0, clarifications=(PreferenceClarification(
        field=field, evidence_text=quote, source_message_id='m', reason='没有给全',
    ),))
    out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
    assert all(c.field != field for c in out.patch.clarifications)
    assert any(x['reason'] == 'ungrounded_clarification_topic' for x in issues)


def test_rejected_date_as_lease_does_not_reenter_through_generated_clarification():
    quote = '12月初入住'
    patch = PreferencePatch(base_revision=0, operations=(PreferenceOperation(
        op='set', field=F.LEASE_TERM, value='十二个月', strength='hard',
        evidence_text=quote, source_message_id='m',
    ),))
    out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
    assert all(v.field != F.LEASE_TERM for v in out.patch.operations)
    assert all(v.field != F.LEASE_TERM for v in out.patch.clarifications)
    assert any(v['reason'] == 'ungrounded_clarification_topic' for v in issues)


@pytest.mark.parametrize('quote', ['周末喜欢跑步，附近有公园会加分', '喜欢附近有公园，不是说我每天去'])
def test_nearby_park_wish_cannot_become_a_frequent_destination_ambiguity(quote):
    from api.domain.preferences import PreferenceClarification
    patch = PreferencePatch(base_revision=0, clarifications=(PreferenceClarification(
        field=F.DESTINATION_FREQUENT, evidence_text=quote, source_message_id='m', reason='公园名称未知',
    ),))
    out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
    assert all(c.field != F.DESTINATION_FREQUENT for c in out.patch.clarifications)
    assert any(x['reason'] == 'ungrounded_clarification_topic' for x in issues)
    assert '公园' in ' '.join(consultation_packet(quote).unprojected_details)



def test_coarse_move_period_is_retained_without_compulsory_exact_date_question():
    from api.domain.preferences import PreferenceClarification
    quote = '下个月中旬搬'
    patch = PreferencePatch(base_revision=0, clarifications=(PreferenceClarification(
        field=F.MOVE_IN_DATE_RANGE, evidence_text=quote, source_message_id='m', reason='结构尚未通过校验',
    ),))
    out, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=patch), state=PreferenceState(), message=quote, client_message_id='m')
    assert not out.patch.clarifications
    assert any(x['reason'] == 'unconfirmed_date_boundaries' for x in issues)
    assert quote in consultation_packet(quote).unprojected_details
