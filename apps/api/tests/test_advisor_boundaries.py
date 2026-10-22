"""SPEC063: captured failure contracts, not an intelligence benchmark."""
from datetime import date

import pytest
from test_rental_language_compatibility import parse, values

from api.domain.consultation_context import consultation_packet
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import (
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.requirement_semantics import relative_calendar_month
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    extraction_reply,
    recover_model_preferences,
)


def recover(message, field, value=None, *, state=None, op='set', strength='hard'):
    state = state or PreferenceState()
    operation = PreferenceOperation(op=op, field=field, value=value, strength=strength if op == "set" else None,
                                    source_message_id='m', evidence_text=message)
    output, issues = recover_model_preferences(RentalPatchModelOutput(reply='ok', patch=PreferencePatch(
        base_revision=state.revision, operations=(operation,))), state=state,
        message=message, client_message_id='m')
    final = apply_preference_patch(state, output.patch, client_message_id='m', user_message=message,
                                   proposed_profile=output.profile).state
    return final, issues


@pytest.mark.parametrize('quote', ['独立卫生间不用强求了', '独卫不强求', '独卫可有可无', 'private bathroom is optional'])
def test_relaxation_survives_recovery_and_clears_old_hard_requirement(quote):
    prior = parse('必须独卫，必须可以做饭，两个人总预算上限2500')
    final, _ = recover(quote, F.PRIVATE_BATHROOM_REQUIRED, False, state=prior)
    actual = values(final)
    assert actual[F.PRIVATE_BATHROOM_REQUIRED].value is False
    assert actual[F.COOKING_REQUIRED].value is True
    assert actual[F.BUDGET_MAX_MONTHLY_SGD].value == 2500
    assert not final.pending_clarifications


def test_incompatible_recovery_must_not_flip_false_into_true():
    final, issues = recover('独卫暂时再想想', F.PRIVATE_BATHROOM_REQUIRED, False)
    assert F.PRIVATE_BATHROOM_REQUIRED not in values(final)
    assert final.pending_clarifications
    assert issues


@pytest.mark.parametrize('quote', ['取消独卫要求', '独卫要求暂不保留'])
def test_remove_cannot_be_replaced_by_asserted_positive(quote):
    prior = parse('必须独卫')
    final, _ = recover(quote, F.PRIVATE_BATHROOM_REQUIRED, state=prior, op='remove')
    assert F.PRIVATE_BATHROOM_REQUIRED not in values(final)


@pytest.mark.parametrize('quote', ['安静比靠近地铁重要', '比起靠近地铁，我更看重安静', 'quiet is more important than being near an MRT station'])
def test_lower_priority_reference_is_not_a_new_station_restriction(quote):
    final, issues = recover(quote, F.TRANSIT_MRT, quote)
    assert F.TRANSIT_MRT not in values(final)
    assert not any(c.field == F.TRANSIT_MRT for c in final.pending_clarifications)
    assert any(i['reason'] == 'station_reference_not_requirement' for i in issues)


def test_positive_station_requirement_still_retained():
    assert F.TRANSIT_MRT in values(parse('必须靠近地铁'))


def test_bus_or_train_is_one_mode_family_and_not_duration_ambiguity():
    quote = '地铁或巴士到医院大概40分钟就行'
    final, _ = recover(quote, F.COMMUTE_MAX_MINUTES, 40, strength='soft')
    actual = values(final)
    assert actual[F.COMMUTE_MAX_MINUTES].value == 40
    assert actual[F.COMMUTE_MAX_MINUTES].strength == 'soft'
    assert actual[F.COMMUTE_MODE].value == 'public_transport'
    assert F.TRANSIT_MRT not in actual
    assert not final.pending_clarifications


def test_alternative_durations_remain_unresolved():
    state = parse('通勤30或40分钟')
    assert F.COMMUTE_MAX_MINUTES not in values(state)
    assert any(c.field == F.COMMUTE_MAX_MINUTES for c in state.pending_clarifications)


def test_station_access_is_not_whole_journey_duration():
    assert F.COMMUTE_MAX_MINUTES not in values(parse('步行到地铁10分钟以内'))


@pytest.mark.parametrize('today,quote,expected', [
    (date(2026,10,22), '明年1月入住', ('2027-01-01','2027-01-31')),
    (date(2026,12,31), '下个月入住', ('2027-01-01','2027-01-31')),
    (date(2027,1,1), '明年2月入住', ('2028-02-01','2028-02-29')),
])
def test_relative_months_use_explicit_clock_and_calendar(today, quote, expected):
    result = relative_calendar_month(quote, today=today)
    assert (result['earliest'],result['latest']) == expected


def test_wrong_model_relative_year_is_rejected_then_auditably_normalized(monkeypatch):
    monkeypatch.setattr('api.domain.requirement_semantics.singapore_today', lambda: date(2026,10,22))
    final, issues = recover('明年1月入住', F.MOVE_IN_DATE_RANGE,
                           {'earliest':'2026-01-01','latest':'2026-01-31'})
    assert values(final)[F.MOVE_IN_DATE_RANGE].value == {'earliest':'2027-01-01','latest':'2027-01-31'}
    assert any(i['reason'] == 'relative_calendar_mismatch' for i in issues)


def test_approximate_month_is_never_fabricated_as_complete_month():
    assert relative_calendar_month('明年1月中旬入住', today=date(2026,10,22)) is None
    assert F.MOVE_IN_DATE_RANGE not in values(parse('明年1月中旬入住'))
    assert any('中旬' in d for d in consultation_packet('明年1月中旬入住').unprojected_details)


@pytest.mark.parametrize('quote', ['没有宠物', '我们没有宠物', 'We have no pets'])
def test_tenant_fact_does_not_require_property_to_ban_pets(quote):
    final, issues = recover(quote, F.POLICY_PETS, 'no')
    assert F.POLICY_PETS not in values(final)
    assert not final.pending_clarifications
    assert any(i['reason']=='tenant_fact_not_property_requirement' for i in issues)


def test_quiet_preference_retains_shift_and_smoking_without_triggering_faq():
    packet = consultation_packet('不想和抽烟的人住。我有夜班，白天要睡觉，安静比装修重要。')
    assert not packet.information_topics
    assert any('抽烟' in d for d in packet.unprojected_details)
    assert any('夜班' in d for d in packet.unprojected_details)
    assert any('白天要睡觉' in d for d in packet.unprojected_details)
    assert consultation_packet('这个房间会不会很吵？').information_topics == ('noise',)


def test_recovery_status_is_not_a_blanket_claim_that_everything_was_unintelligible():
    assert extraction_reply('独卫不再作为要求，做饭要求保留。', 'rules', '独卫不用强求了') == '独卫不再作为要求，做饭要求保留。'



def test_unscreened_amenities_and_workstyle_are_not_lost_or_verified():
    packet = consultation_packet('我们都在家办公，附近有超市就好，安静比靠近地铁重要。')
    assert any('在家办公' in d for d in packet.unprojected_details)
    assert any('超市' in d for d in packet.unprojected_details)
    assert packet.authority == 'user_reports_only_not_verified_listing_facts'
    assert not packet.information_topics


def test_evidence_gap_proposal_does_not_suppress_useful_preliminary_browsing():
    from test_rental_advisor_dialogues import complete, inventory

    from api.domain.rental_advisor import AdvisorProposal
    from api.services.rental_advisor import choose_decision
    state = complete()
    decision = choose_decision(state, '希望安静，先按已有条件找', inventory('primary'),
                               proposal=AdvisorProposal(action='advise', advice='evidence_gap'))
    assert decision.action == 'preview' and decision.candidate_ids
    assert not decision.questions



@pytest.mark.parametrize('quote', ['我自己住', '我独自找房，预算1800', 'I live alone and want to rent a private room'])
def test_explicit_solo_count_uses_same_contract_in_fallback_and_validator(quote):
    assert values(parse(quote))[F.HOUSEHOLD_OCCUPANTS].value == 1


def test_empty_inventory_after_grounded_recovery_explains_inventory_not_incomprehension():
    from test_rental_advisor_dialogues import complete, inventory

    from api.domain.rental_advisor import AdvisorProposal
    from api.services.rental_advisor import choose_decision
    state = complete()
    decision = choose_decision(state, '先看看现有选择', inventory(), previous_state=PreferenceState(),
                               extraction_status='rules', proposal=AdvisorProposal(action='advise', advice='defer'))
    assert decision.action == 'no_suitable_candidates'
    assert not decision.questions and not decision.candidate_ids
    assert 'EMPTY_INVENTORY_AFTER_GROUNDED_RECOVERY' in decision.reason_codes
    assert '稍后再说' not in decision.summary



@pytest.mark.parametrize('quote', ['明年1月15日入住', '下个月3号入住', '明年1月或2月入住'])
def test_relative_specific_days_or_alternatives_are_not_overwritten_with_whole_month(quote):
    assert relative_calendar_month(quote, today=date(2026,10,22)) is None


@pytest.mark.parametrize('value', ['附近有超市就好', '公园附近', 'near a supermarket'])
def test_generic_amenity_reference_cannot_be_a_named_home_area(value):
    final, _ = recover('区域不限，' + value, F.LOCATION_AREA, value, strength='soft')
    assert F.LOCATION_AREA not in values(final)
    assert any(a.field == F.LOCATION_AREA and a.status == 'flexible' for a in final.consultation.acknowledgements)


def test_bonus_bathroom_normalizes_to_soft_preference_not_a_mandatory_boolean_conflict():
    final, issues = recover('独卫只是加分', F.PRIVATE_BATHROOM_REQUIRED, False, strength='soft')
    item = values(final)[F.PRIVATE_BATHROOM_REQUIRED]
    assert item.value is True and item.strength == 'soft'
    assert not final.pending_clarifications
    assert issues  # Normalized, not model-valid output.



def test_english_sentence_negation_cannot_leak_into_another_journey_requirement():
    text = "I work at one-north but do not need to live there. A bus or train ride of about 40 minutes is fine."
    state = parse(text)
    actual = values(state)
    assert actual[F.COMMUTE_MAX_MINUTES].value == 40
    assert actual[F.COMMUTE_MAX_MINUTES].strength == 'soft'
    assert F.TRANSIT_MRT not in actual
    assert not state.pending_clarifications


def test_english_future_statement_is_not_a_noise_question_in_a_different_sentence():
    text = "I will live alone. Quiet matters more than being near an MRT station. I would like to move in next month."
    packet = consultation_packet(text)
    assert not packet.information_topics
    state = parse(text)
    assert F.TRANSIT_MRT not in values(state)
    assert not any(p.field == F.TRANSIT_MRT for p in state.pending_clarifications)
    assert consultation_packet('Will that unit be quiet at night?').information_topics == ('noise',)


def test_decimal_price_is_not_split_into_distinct_sentences():
    from api.domain.requirement_semantics import requirement_clauses
    assert requirement_clauses('Rent S$1600.50. I prefer quiet.') == ['Rent S$1600.50', 'I prefer quiet']



def test_noise_question_marks_remain_questions_without_affecting_other_sentences():
    assert consultation_packet('Quiet?').information_topics == ('noise',)
    assert consultation_packet('What about road noise?').information_topics == ('noise',)


def test_affirmed_workplace_is_independent_of_negated_residential_role():
    from api.domain.requirement_semantics import workplace_literal
    assert workplace_literal('I work at one-north but do not need to live there') == 'one-north'
    assert workplace_literal("I don't work at one-north") is None



def test_negated_need_to_live_at_known_workplace_is_not_a_missing_destination():
    from api.domain.preferences import PreferenceClarification
    state = parse('I work at one-north')
    quote = 'I do not need to live there'
    proposed = RentalPatchModelOutput(reply='ok', patch=PreferencePatch(base_revision=state.revision,
        clarifications=(PreferenceClarification(field=F.LOCATION_AREA, source_message_id='m', evidence_text=quote, reason='No alternative area given'),)))
    fixed, issues = recover_model_preferences(proposed, state=state, message=quote, client_message_id='m')
    final = apply_preference_patch(state, fixed.patch, client_message_id='m', user_message=quote, proposed_profile=fixed.profile).state
    assert not final.pending_clarifications
    assert values(final)[F.DESTINATION_WORKPLACE].value == 'one-north'
    assert any(i['reason'] == 'unnecessary_residential_clarification' for i in issues)



def test_current_turn_destination_also_invalidates_redundant_residential_clarification():
    from api.domain.preferences import PreferenceClarification
    quote = 'I work at one-north but do not need to live there'
    proposed = RentalPatchModelOutput(reply='ok', patch=PreferencePatch(base_revision=0,
        operations=(PreferenceOperation(op='set', field=F.DESTINATION_WORKPLACE, value='one-north', strength='hard', source_message_id='m', evidence_text='I work at one-north'),),
        clarifications=(PreferenceClarification(field=F.LOCATION_AREA, source_message_id='m', evidence_text='do not need to live there', reason='Missing area'),)))
    fixed, issues = recover_model_preferences(proposed, state=PreferenceState(), message=quote, client_message_id='m')
    final = apply_preference_patch(PreferenceState(), fixed.patch, client_message_id='m', user_message=quote, proposed_profile=fixed.profile).state
    assert not final.pending_clarifications
    assert values(final)[F.DESTINATION_WORKPLACE].value == 'one-north'
    assert any(i['reason'] == 'unnecessary_residential_clarification' for i in issues)
