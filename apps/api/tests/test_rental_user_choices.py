"""Current user reports cannot disappear merely because model stored a note."""
from decimal import Decimal

import pytest
from test_rental_decision_pipeline import room
from test_rental_progressive_contract import state

from api.domain.preferences import PreferenceState
from api.domain.rental_decision import decision_evidence
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.rental_user_choices import project_user_choices


def test_exact_failed_row5_user_clause_resolves_missing_visitor_preference():
    report = "我不需要做饭，不带访客，可以接受与屋主同住，也可以租一年。请比较这些房源。"
    facts = {f.topic: f for f in project_user_choices((report,))}
    assert facts["visitors"].value == "not_required"
    assert report[slice(*facts["visitors"].span)] == facts["visitors"].quote == "不带访客"
    assert facts["visitors"].authority == "owned_user_report_not_property_fact"
    row = room(description="No visitors", price=Decimal(1300))
    assert decision_evidence(row, PreferenceState(), reports=(report,)).eligibility == "eligible"
    assert PreferenceState().values == ()


@pytest.mark.parametrize("report", ["房东说不能带访客", "广告写不带访客", "房源不允许访客", "屋主说不带访客", '朋友说“我不需要做饭”',
    "如果我不带访客呢？", "我可以接受与屋主同住吗？", "我不是说不带访客", "不是不接受与屋主同住", "No visitors", "我不介意宠物"])
def test_attributed_hypothetical_quoted_and_property_rules_not_personal_facts(report):
    assert project_user_choices((report,)) == ()


def test_clipped_unverified_note_is_not_a_full_owned_user_report():
    row = room(description="No visitors", price=Decimal(1300))
    assert decision_evidence(row, PreferenceState(), context_quotes=("不带访客",)).eligibility == "needs_clarification"


def test_current_typed_preference_overrides_projection_and_same_report_conflicts_stay_unknown():
    row = room(description="No visitors", price=Decimal(1300))
    prefs = state(("policy.visitors", "required", "hard", "必须带访客"))
    assert decision_evidence(row, prefs, reports=("不带访客",)).eligibility == "excluded"
    assert project_user_choices(("不带访客，我需要带访客",)) == ()


@pytest.mark.parametrize("report,topic,value", [("我没有宠物", "pets", "no_pets"),
    ("不介意和屋主同住", "landlord_resident", "accept_restriction"),
    ("我不能接受与屋主同住", "landlord_resident", "refuse_restriction"),
    ("I do not have visitors", "visitors", "not_required"), ("I do not have pets", "pets", "no_pets"),
    ("I am okay with living with the landlord", "landlord_resident", "accept_restriction"),
    ("访客不作要求", "visitors", "flexible")])
def test_conservative_direct_own_choice_projection(report, topic, value):
    fact, = project_user_choices((report,))
    assert (fact.topic, fact.value, fact.quote, fact.span) == (topic, value, report, (0, len(report)))


def test_native_visitor_parameter_grounding_clear_soft_and_clauses():
    action = RentalNeedChanges(visitors_policy="not_required", evidence_clauses={"visitors_policy": 1}).to_action("不需要做饭，不带访客")
    op, = action.operations
    assert op.f.value == "policy.visitors" and op.v == "not_required" and op.q == "不带访客"
    soft = RentalNeedChanges(visitors_policy="required", soft_fields=("visitors_policy",)).to_action("允许访客更好")
    assert soft.operations[0].s.value == "soft"
    clear = RentalNeedChanges(clear_fields=("visitors_policy",)).to_action("取消访客要求")
    assert clear.operations[0].f.value == "policy.visitors" and clear.operations[0].o == "remove"
    flexible = RentalNeedChanges(visitors_policy="flexible").to_action("访客不作要求")
    assert flexible.operations[0].v == "flexible"


@pytest.mark.parametrize("report", ["广告写不带访客", "如果我不带访客呢？", "访客不作要求", "我需要带访客"])
def test_native_visitor_value_cannot_override_actual_current_choice(report):
    with pytest.raises(ValueError, match="VISITOR_POLICY_REQUIRES_CURRENT_USER_CHOICE"):
        RentalNeedChanges(visitors_policy="not_required").to_action(report)


def test_native_visitor_unknown_and_wrong_types_rejected():
    with pytest.raises(ValueError):
        RentalNeedChanges(visitors_policy="no visitors")
    with pytest.raises(ValueError):
        RentalNeedChanges(visitors_policy=True)


@pytest.mark.parametrize("report", ["广告规定，不带访客", "房东说，不需要做饭，不带访客", "如果需要省钱，不带访客，可以接受与屋主同住"])
def test_attribution_and_hypothetical_scope_survive_comma_boundaries(report):
    assert project_user_choices((report,)) == ()


def test_explicit_self_assertion_separate_from_source_scope_is_not_lost():
    facts = project_user_choices(("广告不能带访客，我不带访客",))
    assert len(facts) == 1 and facts[0].quote == "我不带访客"


def test_actual_occupant_role_change_drops_raw_person_choices_not_typed_state():
    assert project_user_choices(("我没有宠物，不带访客", "更正，不是我住，是替妹妹找房")) == ()
    assert project_user_choices(("我没有宠物", "如果替妹妹找房呢？"))[0].value == "no_pets"


def test_existing_visitor_flexibility_acknowledgement_uses_literal_field_scope():
    from api.domain.preferences import (
        PreferenceAcknowledgement,
        PreferencePatch,
        apply_preference_patch,
    )
    message = "访客不作要求"
    patch = PreferencePatch(base_revision=0, acknowledgements=(PreferenceAcknowledgement(
        field="policy.visitors", status="flexible", source_message_id="current", evidence_text=message),))
    result = apply_preference_patch(PreferenceState(), patch, client_message_id="current", user_message=message, proposed_profile=None)
    assert result.state.consultation.acknowledgements[0].field.value == "policy.visitors"


def test_enumeration_separator_preserves_both_choices_exact_spans_and_source_scope():
    text = "我不带宠物、不带访客，不需要做饭"
    facts = {f.topic: f for f in project_user_choices((text,))}
    assert set(facts) == {"pets", "visitors", "cooking"}
    assert all(text[slice(*f.span)] == f.quote for f in facts.values())
    assert project_user_choices(("广告写不带宠物、不带访客",)) == ()
    assert RentalNeedChanges(visitors_policy="not_required").to_action(text).operations[0].v == "not_required"


def test_native_selected_clause_cannot_drop_original_ad_attribution():
    with pytest.raises(ValueError, match="VISITOR_POLICY_REQUIRES_CURRENT_USER_CHOICE"):
        RentalNeedChanges(visitors_policy="not_required", evidence_clauses={"visitors_policy": 1}).to_action("广告规定，不带访客")


@pytest.mark.parametrize("text,expected", [("一个男生独住单间", "male"), ("女生，一个人住", "female"),
    ("两位女生同住一间", "female"), ("两位女生同住一个房间", "female"), ("一个女生独住单间，预算1500", "female")])
def test_subject_omitted_actual_occupant_statement_keeps_original_proof(text, expected):
    from api.domain.rental_decision import reported_roommate
    fact = next(f for f in project_user_choices((text,)) if f.topic == "occupant_gender")
    assert fact.value == expected and text[slice(*fact.span)] == fact.quote
    assert reported_roommate((text,)) == expected


@pytest.mark.parametrize("text", ["广告说一个男生独住单间", "房东是女生，一个人住", '“两位女生同住一间”', "如果一个男生独住单间呢？", "不是女生，一个人住", "女生，一个人住可以吗？", "朋友说女生，一个人住"])
def test_omitted_subject_needs_real_renter_not_source_owner_hypothesis_or_question(text):
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate((text,)) is None
    assert not any(f.topic == "occupant_gender" for f in project_user_choices((text,)))


@pytest.mark.parametrize("text", ["不带宠物和访客", "我不带宠物和访客", "不带访客及宠物", "我不带宠物、访客"])
def test_shared_negative_object_list_projects_both_without_expanding_quote(text):
    facts = {f.topic: f for f in project_user_choices((text,))}
    assert facts["pets"].value == "no_pets" and facts["visitors"].value == "not_required"
    assert all(f.quote == text and f.span == (0, len(text)) for f in facts.values())
    action = RentalNeedChanges(visitors_policy="not_required", pets="不带宠物").to_action(text)
    assert {op.f.value: op.v for op in action.operations} == {"policy.visitors": "not_required", "household.pets": "none"}


@pytest.mark.parametrize("text", ["广告说不带宠物和访客", "如果我不带宠物和访客呢？", '“我不带宠物和访客”', "不是说不带宠物和访客", "不带宠物和带访客"])
def test_shared_negative_list_preserves_attribution_quote_and_polarity_guards(text):
    assert project_user_choices((text,)) == ()
    with pytest.raises(ValueError):
        RentalNeedChanges(visitors_policy="not_required").to_action(text)


def test_native_no_pet_normalization_passes_the_actual_canonical_validator():
    from api.domain.conversation_agent import ConversationContext
    from api.services.conversation_tools import ConversationTools
    text = "我不带宠物和访客"
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=text, message_id="pets")
    result = tools.execute(RentalNeedChanges(pets="不带宠物", visitors_policy="not_required").to_action(text))
    assert result["status"] == "staged_not_committed"
    assert next(v.value for v in tools.state.values if v.field.value == "household.pets") == "none"
    assert tools.state.values[0].evidence_text == text


def test_legacy_negative_pet_string_does_not_mean_pet_possession():
    row = room(description="No pets", price=Decimal(1300))
    legacy = state(("household.pets", "不带宠物", "hard", "我不带宠物"))
    assert decision_evidence(row, legacy).eligibility == "eligible"
    cat = state(("household.pets", "cat", "hard", "我有一只猫"))
    assert decision_evidence(row, cat).eligibility == "excluded"
    uncertain = state(("household.pets", "不知道", "hard", "我不确定是否养宠物"))
    assert decision_evidence(row, uncertain).eligibility == "needs_clarification"


@pytest.mark.parametrize("text", ["房东说没有宠物", "广告说我没有宠物", "如果没有宠物呢？"])
def test_native_none_cannot_save_a_property_statement_as_household_fact(text):
    with pytest.raises(ValueError, match="PETS_REQUIRES_CURRENT_USER_CHOICE"):
        RentalNeedChanges(pets="none").to_action(text)


def test_unverified_note_and_decontextualized_preference_quote_cannot_establish_gender():
    row = room(description="限女生，普通房1300/月", price=Decimal(1300))
    legacy = state(("budget.max_monthly_sgd", 1500, "hard", "我是女生预算1500"),
        ("household.occupants", 1, "hard", "实际一人入住"))
    assert decision_evidence(row, legacy, reports=("还有其他的吗",), context_quotes=("我是女生",)).eligibility == "needs_clarification"
    assert decision_evidence(row, legacy, reports=("我是女生预算1500", "还有其他的吗")).eligibility == "eligible"


def test_actual_omitted_gender_after_role_change_uses_new_occupant_not_poster():
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate(("我是男生", "更正，是替妹妹找房", "两位女生同住一间")) == "female"
    assert reported_roommate(("一个男生独住单间", "女生，一个人住")) == "female"
    assert reported_roommate(("一个男生独住单间，女生，一个人住",)) is None


@pytest.mark.parametrize("text", ["广告说，我是女生", "房东说，I am female", "如果更换入住人，我是男生"])
def test_actor_attribution_and_conditional_scope_carry_across_gender_clauses(text):
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate((text,)) is None


def test_actual_role_correction_before_later_occupant_clause_preserves_span():
    from api.domain.rental_decision import reported_roommate
    text = "更正，实际帮弟弟找，一个男生住。他需要正常做饭。"
    facts = project_user_choices((text,))
    gender = next(f for f in facts if f.topic == "occupant_gender")
    assert gender.value == "male" and gender.quote == "一个男生住"
    assert text[slice(*gender.span)] == gender.quote
    assert reported_roommate(("我是女生", text)) == "male"


@pytest.mark.parametrize("text", [
    "广告之前描述，更正，实际帮弟弟找，一个男生住。",
    "如果更正，实际帮弟弟找，一个男生住。",
    "朋友说，实际帮弟弟找，一个男生住。",
    '他说“更正，实际帮弟弟找，一个男生住。”',
    "更正，实际帮弟弟找，一个男生住过。",
    "之前，一个男生住。",
    "有人，一个男生住。",
    "并非，一个男生住。",
])
def test_later_clause_never_discards_source_hypothetical_or_past_scope(text):
    assert not any(f.topic == "occupant_gender" for f in project_user_choices((text,)))


@pytest.mark.parametrize('rule,report', [
    ('仅华人', '广告说，我是华人'),
    ('仅学生', '如果可以，我是学生'),
    ('仅学生', '广告说，我是学生'),
    ('仅华人', '朋友说，我是华人'),
    ('仅华人', '“我是华人”'),
    ('仅学生', '不是，我是学生'),
])
def test_tenant_qualification_carries_complete_source_hypothesis_quote_scope(rule, report):
    prefs = state(('household.occupants', 1, 'hard', '一人住'),
                  ('budget.max_monthly_sgd', 1500, 'hard', '预算1500'))
    row = room(description=f'普通房1300/月。{rule}', price=Decimal(1300))
    decision = decision_evidence(row, prefs, reports=(report,))
    assert decision.eligibility == 'needs_clarification'
    assert all(c.outcome != 'pass' for c in decision.conditions if c.topic == 'tenant_qualification')


def test_clipped_context_note_is_never_tenant_qualification_authority():
    prefs = state(('household.occupants', 1, 'hard', '一人住'),
                  ('budget.max_monthly_sgd', 1500, 'hard', '预算1500'))
    row = room(description='普通房1300/月。仅华人', price=Decimal(1300))
    assert decision_evidence(row, prefs, reports=('继续比较',),
                             context_quotes=('我是华人',)).eligibility == 'needs_clarification'



@pytest.mark.parametrize('topic,old_value,current', [
    ('visitors', 'accept_restriction', '我需要带访客'),
    ('cooking', 'none', '我需要正常做饭'),
    ('landlord_resident', 'accept_restriction', '我不能接受与屋主同住'),
    ('pets', 'no_pets', '我有一只猫'),
    ('occupant_gender', 'female', '一个男生住'),
])
def test_later_literal_user_choice_invalidates_only_same_topic_old_closed_answer(topic, old_value, current):
    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        reduce_eligibility_answers,
    )
    previous = EligibilityAnswer(topic=topic, value=old_value, status='answered',
        quote='先前回答', question_signature='a' * 64)
    unrelated_topic, unrelated_value = ('cooking', 'none') if topic != 'cooking' else ('visitors', 'accept_restriction')
    unrelated = EligibilityAnswer(topic=unrelated_topic, value=unrelated_value, status='answered',
        quote='其他回答', question_signature='b' * 64)
    reduced = reduce_eligibility_answers((previous, unrelated), message=current)
    assert not any(a.topic == topic for a in reduced)
    assert unrelated in reduced
    assert all(a in (previous, unrelated) for a in reduced)  # No fabricated question-bound answer.


def test_current_visitor_assertion_is_not_overwritten_by_old_closed_answer():
    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        reduce_eligibility_answers,
    )
    previous = EligibilityAnswer(topic='visitors', value='accept_restriction', status='answered',
        quote='可以', question_signature='a' * 64)
    current = '我需要带访客'
    reduced = reduce_eligibility_answers((previous,), message=current)
    prefs = state(('household.occupants', 1, 'hard', '一人住'),
                  ('budget.max_monthly_sgd', 1500, 'hard', '预算1500'))
    row = room(description='普通房1300/月。No visitors', price=Decimal(1300))
    assert decision_evidence(row, prefs, reports=(current,), eligibility_answers=reduced).eligibility == 'excluded'


@pytest.mark.parametrize('message', ['如果我需要带访客呢？', '广告说，我需要带访客', '“我需要带访客”', '预算1400'])
def test_unasserted_or_unrelated_report_cannot_invalidate_bound_answers(message):
    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        reduce_eligibility_answers,
    )
    previous = EligibilityAnswer(topic='visitors', value='accept_restriction', status='answered',
        quote='可以', question_signature='a' * 64)
    assert reduce_eligibility_answers((previous,), message=message) == (previous,)


def test_newest_complete_owned_report_supersedes_prior_literal_but_same_report_conflict_stays_unknown():
    facts = project_user_choices(('不带访客', '我需要带访客'))
    assert next(f for f in facts if f.topic == 'visitors').value == 'required'
    assert project_user_choices(('不带访客，我需要带访客',)) == ()
    preserved = project_user_choices(('我需要带访客', '广告说，不带访客'))
    assert next(f for f in preserved if f.topic == 'visitors').value == 'required'


def test_current_contradictory_choices_cannot_reuse_old_closed_permission():
    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        reduce_eligibility_answers,
    )
    previous = EligibilityAnswer(topic='visitors', value='accept_restriction', status='answered',
        quote='可以', question_signature='a' * 64)
    assert reduce_eligibility_answers((previous,), message='不带访客，我需要带访客') == ()


@pytest.mark.parametrize('message,gender', [
    ('实际入住是我，一个女生。每月预算1500。', 'female'),
    ('我在SMU会计学院上课，是男生，一个人独享卧室。', 'male'),
    ('实际入住者是我，一位女性。', 'female'),
    ('更正，实际入住是我，一个女生。', 'female'),
    ('我在学校读书，是女生，一个人住。', 'female'),
])
def test_actual_actor_and_adjacent_closed_gender_apposition_keep_joint_source_span(message, gender):
    from api.domain.rental_decision import reported_roommate
    fact = next(f for f in project_user_choices((message,)) if f.topic == 'occupant_gender')
    assert fact.value == gender and message[slice(*fact.span)] == fact.quote
    assert reported_roommate((message,)) == gender


@pytest.mark.parametrize('message', [
    '广告说，实际入住是我，一个女生。',
    '假设实际入住是我，一个女生呢？',
    '“实际入住是我，一个女生”',
    '不是实际入住是我，一个女生。',
    '我帮妹妹找房，是男生，一个人住。',
    '我在学校读书，房东是男生，一个人住。',
])
def test_adjacent_gender_never_binds_source_hypothesis_quote_negation_or_other_actor(message):
    assert not any(f.topic == 'occupant_gender' for f in project_user_choices((message,)))


def test_current_actor_apposition_supersedes_older_gender_without_losing_role_fence():
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate(('我是男生', '实际入住是我，一个女生。')) == 'female'
    assert reported_roommate(('更正，帮妹妹找房', '我在学校读书，是男生，一个人住。')) is None


@pytest.mark.parametrize('message', ['没有宠物和访客', '我没有宠物及访客', '我没有宠物、访客'])
def test_actual_coordinated_absence_retains_same_original_span(message):
    facts = {f.topic: f for f in project_user_choices((message,))}
    assert facts['pets'].value == 'no_pets' and facts['visitors'].value == 'not_required'
    assert facts['pets'].quote == facts['visitors'].quote == message
    assert all(message[slice(*f.span)] == f.quote for f in facts.values())


@pytest.mark.parametrize('message', ['广告说没有宠物和访客', '如果没有宠物和访客呢？', '“没有宠物和访客”', '不是没有宠物和访客'])
def test_attributed_or_unasserted_coordinated_absence_is_not_owned_choice(message):
    assert project_user_choices((message,)) == ()


def test_literal_can_live_with_owner_means_owned_acceptance_not_property_permission():
    assert project_user_choices(('可以与屋主同住',))[0].value == 'accept_restriction'
    assert project_user_choices(('我可以和房东同住',))[0].value == 'accept_restriction'
    assert project_user_choices(('广告说可以与屋主同住',)) == ()
    assert project_user_choices(('是否可以与屋主同住？',)) == ()
    assert not any(f.value == 'accept_restriction' for f in project_user_choices(('不可以与屋主同住',)))


@pytest.mark.parametrize('message', [
    '实际入住是我，一个女生，有窗更好但不是必须',
    '实际入住是我，一个女生，独卫并非必须',
    '有窗不是硬性要求，实际入住是我，一个女生',
])
def test_unrelated_negated_obligation_does_not_erase_actual_actor_gender(message):
    from api.domain.rental_decision import reported_roommate
    facts = project_user_choices((message,))
    gender = next(f for f in facts if f.topic == 'occupant_gender')
    assert gender.value == 'female' and message[slice(*gender.span)] == gender.quote
    assert reported_roommate((message,)) == 'female'


@pytest.mark.parametrize('message', [
    '实际入住是我，一个女生，但不是我入住',
    '实际入住是我，我不是女生',
    '假设实际入住是我，一个女生，有窗不是必须',
    '“实际入住是我，一个女生”，有窗不是必须',
    '广告说，实际入住是我，一个女生，有窗不是必须',
    '实际入住是我，一个女生，但我不确定',
])
def test_negated_modality_mask_never_erases_negative_fact_role_quote_or_uncertainty(message):
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate((message,)) is None
    assert not any(f.topic == 'occupant_gender' for f in project_user_choices((message,)))


@pytest.mark.parametrize('message', [
    '实际入住的是弟弟，一个男生，不是我住',
    '实际入住者是朋友，一位男性，我不入住',
    '实际入住人是张三，一个男生，并非我入住',
])
def test_explicit_actual_other_actor_apposition_allows_only_poster_role_denial(message):
    from api.domain.rental_decision import reported_roommate
    gender = next(f for f in project_user_choices((message,)) if f.topic == 'occupant_gender')
    assert gender.value == 'male' and message[slice(*gender.span)] == gender.quote
    assert reported_roommate(('我是女生', message)) == 'male'


@pytest.mark.parametrize('message', [
    '实际入住的是我，一个女生，不是我住',
    '实际入住的是我一个女生，一个男生，不是我住',
    '实际入住的是弟弟，一个男生，不是弟弟住',
    '实际入住的是弟弟，一个男生，不是男生',
    '实际入住的是弟弟，一个男生，不是我住但也不是弟弟住',
    '广告说，实际入住的是弟弟，一个男生，不是我住',
    '假设实际入住的是弟弟，一个男生，不是我住',
    '“实际入住的是弟弟，一个男生，不是我住”',
])
def test_nonself_joint_actor_scope_never_waives_target_negation_or_unowned_assertion(message):
    from api.domain.rental_decision import reported_roommate
    assert not any(f.topic == 'occupant_gender' for f in project_user_choices((message,)))
    assert reported_roommate((message,)) is None


def test_actual_other_actor_gender_not_inferred_from_relation_or_poster_gender():
    from api.domain.rental_decision import reported_roommate
    assert reported_roommate(('实际入住的是弟弟，不是我住',)) is None
    assert reported_roommate(('实际入住的是朋友，一个男生，我是女生',)) == 'male'
    assert reported_roommate(('实际入住的是朋友，一个男生。实际入住的是朋友，一个女生。',)) is None
