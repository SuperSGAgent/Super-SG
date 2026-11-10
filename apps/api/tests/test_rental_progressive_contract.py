"""Independent source restrictions must precede personalized cards and questions."""
from decimal import Decimal

import pytest
from test_rental_decision_pipeline import room

from api.domain.preferences import (
    PreferenceAcknowledgement,
    PreferenceState,
    PreferenceValue,
)
from api.domain.rental_decision import decision_evidence
from api.domain.rental_progressive import progressive_plan


def state(*entries):
    return PreferenceState(values=tuple(PreferenceValue(field=f, value=v, strength=s,
        source_message_id="user", evidence_text=q) for f, v, s, q in entries))


def decision(source, prefs=None, *, reports=(), tags=()):
    from api.domain.rental_candidate_evidence import inspect_candidate
    row = room(description=source, price=Decimal(1300))
    row.advisor_evidence = inspect_candidate(title=row.title, description=source,
        listing_type="room", metadata={"source_details": {"tags": list(tags)}})
    return decision_evidence(row, prefs or PreferenceState(), reports=reports)


@pytest.mark.parametrize("source", ["只招女生", "限女生", "Female tenants only"])
def test_gender_unknown_is_not_compatible_or_automatic_recommendation(source):
    result = decision(source)
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "occupant_gender" and c.outcome == "needs_user" for c in result.conditions)
    assert result.automatic_route == "eligible_for_measurement"  # legacy contract only
    assert progressive_plan([result], PreferenceState()).question.optional


def test_gender_known_matches_conflicts_and_role_changes_use_actual_occupant():
    assert decision("限女生", reports=("我是女生",)).eligibility == "eligible"
    assert decision("限女生", reports=("我是男生",)).eligibility == "excluded"
    changed = decision("限女生", reports=("我是男生", "更正，替妹妹找房"))
    assert changed.eligibility == "needs_clarification"
    assert decision("限女生", reports=("我是男生", "更正，替妹妹找房", "实际入住者是一个女生")).eligibility == "eligible"


@pytest.mark.parametrize("report", ["屋主是女生", "如果我是女生呢", "朋友说女生房不错", "我叫小丽", "我是NUS学生"])
def test_source_or_unaccepted_identity_never_proves_gender(report):
    assert decision("只招女生", reports=(report,)).eligibility == "needs_clarification"


@pytest.mark.parametrize("source,topic", [("不可煮", "cooking"), ("No cooking", "cooking"),
    ("不允许访客", "visitors"), ("No visitors", "visitors"),
    ("与屋主同住", "landlord_resident"), ("Landlord lives here", "landlord_resident")])
def test_substantive_restriction_without_user_choice_is_material(source, topic):
    result = decision(source)
    assert result.eligibility == "needs_clarification"
    plan = progressive_plan([result], PreferenceState())
    assert plan.action == "ask_user" and plan.question.topic == topic
    assert plan.question.source_references


def test_known_cooking_and_landlord_choices_are_not_asked_again():
    no_cook = state(("cooking.required", False, "soft", "不要求做饭"))
    assert decision("不可煮", no_cook).eligibility == "eligible"
    must_cook = state(("cooking.required", True, "hard", "必须做饭"))
    assert decision("不可煮", must_cook).eligibility == "excluded"
    accept = state(("landlord_resident.accepted", True, "soft", "接受屋主同住"))
    reject = state(("landlord_resident.accepted", False, "hard", "不要屋主同住"))
    assert decision("与屋主同住", accept).eligibility == "eligible"
    assert decision("与屋主同住", reject).eligibility == "excluded"


@pytest.mark.parametrize("source", ["不是只招女生", "男女不限", "不限男生", "不再禁止做饭", "无屋主同住", "No landlord living here"])
def test_negated_rule_does_not_manufacture_user_question(source):
    result = decision(source)
    assert result.eligibility == "eligible"
    assert progressive_plan([result], PreferenceState()).question is None


def test_conflicting_tags_and_multi_offer_rules_need_source_not_user_identity():
    for result in [decision("男女不限", tags=("限男生",)),
                   decision("普通房限女生，另外主人房不限")]:
        assert result.eligibility == "needs_clarification"
        assert any(c.outcome == "needs_source" for c in result.conditions)
        assert progressive_plan([result], PreferenceState()).question is None


def test_two_occupants_excluded_from_one_only_even_with_budget_and_price():
    two = state(("household.occupants", 2, "hard", "两个人住"))
    assert decision("只限一人", two).eligibility == "excluded"
    assert decision("仅限1人", two).eligibility == "excluded"


@pytest.mark.parametrize("source", ["只限华人", "只租中国公民", "只限夫妻", "Chinese only"])
def test_sensitive_or_relationship_restriction_not_inferred_from_language(source):
    result = decision(source, reports=("我是中国留学生，和同学找房",))
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "tenant_qualification" for c in result.conditions)


def test_missing_property_fact_is_source_work_not_user_invented_confirmation():
    prefs = state(("cooking.required", True, "hard", "必须做饭"))
    result = decision("靠近地铁", prefs)
    assert result.eligibility == "needs_clarification"
    plan = progressive_plan([result], prefs)
    assert plan.action == "verify_source" and plan.question is None


def test_safe_alternative_wins_over_unnecessary_sensitive_question():
    safe, restricted = decision("无屋主同住"), decision("限女生，不允许访客")
    plan = progressive_plan([restricted, safe], PreferenceState())
    assert plan.action == "compare_eligible"
    assert plan.eligible_ids == (safe.listing_id,)
    assert plan.needs_clarification_ids == (restricted.listing_id,)
    assert plan.question is None and not plan.complete


def test_question_signature_no_repeat_and_decline_do_not_become_pass():
    result = decision("不允许访客")
    first = progressive_plan([result], PreferenceState())
    again = progressive_plan([result], PreferenceState(), previously_asked=(first.question.signature,))
    assert again.question is None and again.action == "question_already_addressed"
    declined = progressive_plan([result], PreferenceState(), message="不方便回答")
    assert declined.question is None and result.eligibility == "needs_clarification"
    prefs = PreferenceState(consultation={"acknowledgements": [PreferenceAcknowledgement(
        field="policy.visitors", status="declined", source_message_id="user", evidence_text="先不回答访客问题")]})
    assert progressive_plan([result], prefs).question is None


def test_price_unknown_with_budget_remains_source_pending_not_qualified():
    row = room(description="两个人住租金面议", price=None)
    prefs = state(("budget.max_monthly_sgd", 1500, "hard", "预算1500"))
    result = decision_evidence(row, prefs)
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "party_monthly_price" and c.outcome == "needs_source" for c in result.conditions)


def test_flexible_cooking_answer_resolves_user_choice_not_property_fact():
    prefs = PreferenceState(consultation={"acknowledgements": [PreferenceAcknowledgement(
        field="cooking.required", status="flexible", source_message_id="user", evidence_text="做饭都可以不要求")]})
    assert decision("不可煮", prefs).eligibility == "eligible"
    required = state(("cooking.required", True, "hard", "必须做饭"))
    required.consultation = prefs.consultation
    assert decision("房源出租", required).eligibility == "needs_clarification"


def test_explicit_student_and_couple_reports_resolve_without_inference():
    assert decision("只限学生", reports=("我是NUS学生",)).eligibility == "eligible"
    assert decision("只限夫妻", reports=("我们是夫妻",)).eligibility == "eligible"
    assert decision("只限夫妻", reports=("我和同学一起住",)).eligibility == "needs_clarification"
    assert decision("只限学生", reports=("我是学生", "更正，实际入住者是朋友")).eligibility == "needs_clarification"


@pytest.mark.parametrize("report", ["I am a woman", "We are two female students", "I am female"])
def test_explicit_english_occupant_gender_is_supported(report):
    assert decision("Female tenants only", reports=(report,)).eligibility == "eligible"


def test_legacy_two_person_requirement_also_enforces_single_only_restriction():
    prefs = state(("two_occupants.required", True, "hard", "必须可以两个人住"))
    assert decision("只招一人", prefs).eligibility == "excluded"


def test_light_cooking_exception_is_not_reintroduced_as_prohibition():
    prefs = state(("cooking.required", True, "hard", "可以小煮就够"))
    assert decision("不可煮，但可以小煮", prefs).eligibility == "eligible"


def test_hard_budget_applies_even_without_precomputed_screening_failure():
    prefs = state(("household.occupants", 1, "hard", "一人入住"),
                  ("budget.max_monthly_sgd", 1200, "hard", "最高预算1200"))
    assert decision("普通房1300一个月", prefs).eligibility == "excluded"
    target = state(("household.occupants", 1, "hard", "一人入住"),
                   ("budget.target_monthly_sgd", 1200, "soft", "预算目标1200"))
    assert decision("普通房1300一个月", target).eligibility == "eligible"


def test_hard_unknown_screening_stays_source_work_not_match():
    from types import SimpleNamespace
    row = room(description="广告没有说明浴室", price=Decimal(1300))
    row.screening = SimpleNamespace(decisions=(SimpleNamespace(kind="HARD", status="UNKNOWN",
        evidence=SimpleNamespace(field="private_bathroom")),))
    result = decision_evidence(row, PreferenceState())
    assert result.eligibility == "needs_clarification"
    assert any(c.outcome == "needs_source" for c in result.conditions)


def test_normalized_negative_with_positive_raw_permission_is_source_conflict():
    row = room(description="可以做饭", price=Decimal(1300))
    row.cooking_allowed = False
    prefs = state(("cooking.required", True, "hard", "必须做饭"))
    result = decision_evidence(row, prefs)
    assert result.eligibility == "needs_clarification"
    assert any(c.outcome == "needs_source" for c in result.conditions)


def test_exact_optional_self_report_can_resolve_ad_qualification_without_guess():
    assert decision("只限华人", reports=("我是华人",)).eligibility == "eligible"
    assert decision("只租中国公民", reports=("我是中国公民",)).eligibility == "eligible"
    assert decision("只租中国公民", reports=("我是华人",)).eligibility == "needs_clarification"
    assert decision("Chinese only", reports=("I am Chinese",)).eligibility == "eligible"
    assert decision("只限华人", reports=("我是华人", "更正，实际入住者是朋友")).eligibility == "needs_clarification"


@pytest.mark.parametrize("source,topic", [("与女屋主1对1同住", "landlord_resident"),
    ("与男房东同住", "landlord_resident"), ("不带人", "visitors"), ("不能带人", "visitors"),
    ("禁止烹饪", "cooking"), ("仅华人", "tenant_qualification")])
def test_independent_peer_generic_source_condition_counterexamples(source, topic):
    result = decision(source)
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == topic for c in result.conditions)


def test_expanded_cooking_prohibition_also_conflicts_with_accepted_need():
    prefs = state(("cooking.required", True, "hard", "必须能做饭"))
    assert decision("禁止烹饪", prefs).eligibility == "excluded"


def test_equal_impact_restrictions_prefer_lifestyle_before_sensitive_identity():
    plan = progressive_plan([decision("限女生，不带人，禁止烹饪，与女屋主1对1同住")], PreferenceState())
    assert plan.question.topic == "cooking"


@pytest.mark.parametrize("report", ['朋友说“我是女生”', 'Someone said "I am female"', '他说我是女生'])
def test_quoted_or_attributed_first_person_is_not_an_occupant_fact(report):
    assert decision("限女生", reports=(report,)).eligibility == "needs_clarification"


@pytest.mark.parametrize("source", ["Only female tenants", "Women only", "Ladies only", "Chinese tenants only", "Live-in landlord", "Owner occupied", "仅女生", "不可以炒菜", "禁止带人", "不接受访客", "不可带朋友回家", "No couple room", "不租情侣", "访客必须事先获得同意"])
def test_unknown_restrictive_wording_cannot_silently_become_compatible(source):
    assert decision(source).eligibility == "needs_clarification"


@pytest.mark.parametrize("source", ["No cooking restrictions", "No visitors restriction", "仅1000/月", "无中介费", "No agent fees"])
def test_nonrestrictive_scope_and_price_only_not_false_restrictions(source):
    assert decision(source).eligibility == "eligible"


def test_unclassified_rule_preserves_whole_clause_span_and_source_uncertainty():
    row = room(description="访客必须事先获得同意", price=Decimal(1300))
    result = decision_evidence(row, PreferenceState())
    condition, = result.conditions
    assert condition.topic == "unclassified_condition" and condition.outcome == "needs_source"
    assert row.description[slice(*condition.span)] == condition.quote


def test_budget_and_destination_changes_do_not_repeat_gender_question():
    restriction = decision("限女生")
    first = progressive_plan([restriction], PreferenceState())
    prefs = state(("budget.max_monthly_sgd", 1500, "hard", "预算1500"),
                  ("destination.school", "NUS", "soft", "在NUS上课"))
    assert progressive_plan([restriction], prefs, previously_asked=(first.question.signature,)).question is None


@pytest.mark.parametrize("source", ["如果只招女生会怎样", "是否只限女生？", "No cooking allowed?", "假设不可煮饭", "例子：只限女生"])
def test_source_hypothetical_and_question_are_not_asserted_rules(source):
    assert decision(source, reports=("我是男生",)).eligibility == "eligible"


@pytest.mark.parametrize("source", ["No owner occupied", "Without live-in landlord", "没有女屋主同住"])
def test_negated_co_residence_does_not_force_acceptance_question(source):
    assert decision(source).eligibility == "eligible"


def test_near_restricted_frontier_may_justify_one_question_before_only_remote_choices():
    near, far = decision("限女生"), decision("无屋主同住")
    plan = progressive_plan([near, far], PreferenceState(), preferred_ids=(near.listing_id,))
    assert plan.action == "ask_user" and plan.question.topic == "occupant_gender"
    assert plan.eligible_ids == (far.listing_id,)
    # Declining does not loop, erase a compatible alternative or infer gender.
    assert progressive_plan([near, far], PreferenceState(), preferred_ids=(near.listing_id,),
        previously_asked=(plan.question.signature,)).action == "compare_eligible"


def test_near_compatible_alternative_avoids_unnecessary_eligibility_question():
    restricted, near = decision("限女生"), decision("无屋主同住")
    assert progressive_plan([restricted, near], PreferenceState(),
        preferred_ids=(near.listing_id, restricted.listing_id)).action == "compare_eligible"


@pytest.mark.parametrize("source,field,value", [("可煮", "cooking.required", True),
    ("可以正常做饭", "cooking.required", True), ("无屋主同住", "landlord_resident.accepted", False),
    ("房东不住", "landlord_resident.accepted", False), ("独立卫生间", "private_bathroom.required", True)])
def test_coherent_raw_permission_satisfies_requirement_when_normalized_field_missing(source, field, value):
    prefs = state((field, value, "hard", "明确的已接受需求"))
    result = decision(source, prefs)
    assert result.eligibility == "eligible"
    assert any(c.outcome == "pass" and c.user_field == field for c in result.conditions)


def test_multiple_offer_permission_never_crosses_rooms():
    prefs = state(("cooking.required", True, "hard", "必须做饭"))
    assert decision("普通房不可煮，另外主人房可煮", prefs).eligibility == "needs_clarification"


def test_contact_only_policy_is_not_an_occupant_qualification():
    assert decision("只跟当事人协商，请谢绝男性咨询，价格1,300/月").eligibility == "eligible"
    assert decision("Living with 1:1 Female Landlord - NO Couple Room", state(
        ("landlord_resident.accepted", True, "soft", "接受与屋主同住"),
        ("household.occupants", 1, "hard", "只有我一个人"))).eligibility == "eligible"


def test_not_female_only_is_not_a_new_unknown_restriction():
    assert decision("Not female only; any gender welcome").eligibility == "eligible"


def test_raw_light_permission_satisfies_only_accepted_light_requirement():
    light = state(("cooking.required", True, "hard", "可小煮就够"))
    normal = state(("cooking.required", True, "hard", "必须正常做饭"))
    assert decision("可以小煮", light).eligibility == "eligible"
    assert decision("可以小煮", normal).eligibility == "needs_clarification"


def test_no_overnight_guests_distinct_from_no_daytime_visitors():
    yes = state(("policy.visitors", "允许访客", "hard", "必须可以带访客"))
    result = decision("No overnight guests", yes)
    assert result.eligibility == "needs_clarification"  # not a proved day-visit conflict
    assert progressive_plan([result], yes).question.topic == "overnight_visitors"
    none = state(("policy.visitors", "不需要", "soft", "不需要访客"))
    assert decision("No overnight guests", none).eligibility == "eligible"


def test_no_pets_compares_actual_pet_fact_not_assumed_identity():
    assert decision("No pets").eligibility == "needs_clarification"
    none = state(("household.pets", "none", "hard", "没有宠物"))
    cat = state(("household.pets", "cat", "hard", "有一只猫"))
    assert decision("No pets", none).eligibility == "eligible"
    assert decision("No pets", cat).eligibility == "excluded"


def test_english_owner_gender_not_a_tenant_gender_and_one_couple_rule_not_cover_owner():
    prefs = state(("household.occupants", 1, "hard", "一个人住"))
    result = decision("Living with 1:1 Female Landlord - NO Couple Room", prefs)
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "landlord_resident" and c.outcome == "needs_user" for c in result.conditions)
    assert not any(c.topic == "occupant_gender" for c in result.conditions)


def test_sensitive_optional_question_exposes_exact_condition_not_generic_unknown_rule():
    result = decision("只限华人")
    plan = progressive_plan([result], PreferenceState())
    assert "只限华人" in plan.question.text and "不回答" in plan.question.text


@pytest.mark.parametrize("source", ["禁煮", "不许养宠物", "No smoking", "禁止吸烟"])
def test_explicit_residential_rules_do_not_pass_when_unclassified(source):
    assert decision(source).eligibility == "needs_clarification"


def screened_unknown(row, field, criterion_type=None):
    from types import SimpleNamespace
    row.screening = SimpleNamespace(decisions=(SimpleNamespace(kind="HARD", status="UNKNOWN",
        type=criterion_type or field, evidence=SimpleNamespace(field=field)),))
    return row


def test_hard_commute_unknown_cannot_deadlock_advertisement_admission():
    row = screened_unknown(room(description="普通房1300/月", price=Decimal(1300)), "commute.max_minutes")
    prefs = state(("commute.max_minutes", 30, "hard", "必须30分钟以内"))
    result = decision_evidence(row, prefs)
    assert result.eligibility == "eligible"
    assert not any(c.field == "commute.max_minutes" for c in result.conditions)
    assert not progressive_plan([result], prefs).complete  # route completion owns later stage


@pytest.mark.parametrize("field,source,pref,value", [("cooking_allowed", "可煮", "cooking.required", True),
    ("landlord_resident", "无屋主同住", "landlord_resident.accepted", False),
    ("private_bathroom", "独立卫生间", "private_bathroom.required", True)])
def test_same_field_raw_proof_resolves_only_duplicate_normalization_unknown(field, source, pref, value):
    row = screened_unknown(room(description=source, price=Decimal(1300)), field)
    result = decision_evidence(row, state((pref, value, "hard", "已确认的需求")))
    assert result.eligibility == "eligible"
    assert not any(c.topic == "required_source_evidence" for c in result.conditions)


def test_unrelated_missing_hard_property_fact_is_not_laundered_by_cooking_permission():
    row = screened_unknown(room(description="可煮", price=Decimal(1300)), "private_bathroom")
    result = decision_evidence(row, state(("cooking.required", True, "hard", "必须能做饭")))
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "required_source_evidence" and c.field == "private_bathroom" for c in result.conditions)


def test_multi_offer_permission_cannot_resolve_hard_normalized_unknown():
    row = screened_unknown(room(description="普通房不可煮，另外主人房可煮", price=Decimal(1300)), "cooking_allowed")
    result = decision_evidence(row, state(("cooking.required", True, "hard", "必须能做饭")))
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "required_source_evidence" for c in result.conditions)


@pytest.mark.parametrize("party,source", [(1, "两个人住1200一个月"), (2, "一个人住1200一个月")])
def test_only_other_party_monthly_offer_cannot_be_borrowed_from_normalized_amount(party, source):
    row = room(description=source, price=Decimal(1200))
    prefs = state(("household.occupants", party, "hard", "入住人数明确"),
                  ("budget.max_monthly_sgd", 1500, "hard", "预算1500"))
    result = decision_evidence(row, prefs)
    assert result.comparable_monthly_total is None
    assert result.price_status == "party_or_period_unknown"
    assert result.eligibility == "needs_clarification"
    assert any(c.topic == "party_monthly_price" for c in result.conditions)


def test_exact_party_offer_keeps_current_proven_quote_and_multi_room_does_not_borrow():
    prefs = state(("household.occupants", 2, "hard", "两个人住"),
                  ("budget.max_monthly_sgd", 1500, "hard", "预算1500"))
    exact = decision_evidence(room(description="两个人住1200一个月", price=Decimal(1200)), prefs)
    assert exact.comparable_monthly_total == 1200 and exact.eligibility == "eligible"
    mixed = decision_evidence(room(description="普通房一人1200/月，另外主人房两人1500/月", price=Decimal(1500)), prefs)
    assert mixed.comparable_monthly_total is None


@pytest.mark.parametrize('target', ['租房给上晚班的女性', '出租给轮班工作的女士', '只租给有稳定工作的女生'])
def test_tenant_targeted_gender_keeps_unparsed_descriptor_separate_from_gender_atom(target):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description=f'普通房1300/月。{target}。仅华人', price=Decimal(1300))
    prefs = state(('household.occupants', 1, 'hard', '一人'), ('budget.max_monthly_sgd', 1500, 'hard', '1500'))
    male = decision_evidence(row, prefs, reports=('一个男生住',))
    assert male.eligibility == 'excluded'
    gender = next(c for c in male.conditions if c.topic == 'occupant_gender' and c.required_value == 'female')
    assert gender.quote in {'女性', '女士', '女生'}
    assert row.description[slice(*gender.span)] == gender.quote
    female = decision_evidence(row, prefs, reports=('女生，一个人住。我是华人',))
    assert female.eligibility == 'needs_clarification'
    unknown = [c for c in female.conditions if c.topic == 'unclassified_condition']
    assert unknown and any(c.outcome == 'needs_source' for c in unknown)
    assert all(row.description[slice(*c.span)] == c.quote for c in unknown)


@pytest.mark.parametrize('description', [
    '女屋主出租普通房', '租房给跟女性屋主同住的租客',
    '如果租房给上晚班的女性呢？', '不是只租给上晚班的女性',
])
def test_targeted_gender_never_borrows_owner_hypothesis_or_negated_condition(description):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description=f'普通房1300/月。{description}', price=Decimal(1300))
    result = decision_evidence(row, state(), reports=('一个男生住',))
    assert not any(c.topic == 'occupant_gender' and c.outcome == 'conflict' for c in result.conditions)


def test_classified_gender_does_not_cover_another_unresolved_restriction_in_same_clause():
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description='普通房1300/月。限女生 禁烟', price=Decimal(1300))
    result = decision_evidence(row, state(), reports=('女生，一个人住',))
    assert result.eligibility == 'needs_clarification'
    assert any(c.topic == 'smoking' and c.outcome == 'needs_user' for c in result.conditions)


@pytest.mark.parametrize('target', ['租房给一位女生', '只租给女生', '仅限一位女性'])
def test_simple_tenant_gender_with_only_count_glue_is_not_unclassified(target):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    result = decision_evidence(room(description=f'普通房1300/月。{target}', price=Decimal(1300)),
                               state(), reports=('女生，一个人住',))
    assert result.eligibility == 'eligible'


@pytest.mark.parametrize('rule', ['禁止吸烟', '禁烟', 'No smoking', 'Non-smokers only'])
def test_smoking_is_actual_behavior_clarification_not_unknown_source(rule):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    from api.domain.rental_eligibility_answers import bind_eligibility_answer
    row = room(description=f'普通房1300/月。{rule}', price=Decimal(1300))
    pending = decision_evidence(row, state())
    assert pending.eligibility == 'needs_clarification'
    assert any(c.topic == 'smoking' and c.outcome == 'needs_user' for c in pending.conditions)
    plan = progressive_plan((pending,), state())
    assert plan.action == 'ask_user' and plan.question.topic == 'smoking'
    bound = bind_eligibility_answer('不抽烟', topic='smoking', question_signature=plan.question.signature, question_owned=True)
    assert bound.value == 'no_smoking'
    assert decision_evidence(row, state(), eligibility_answers=(bound,)).eligibility == 'eligible'
    assert decision_evidence(row, state(), reports=('我不吸烟',)).eligibility == 'eligible'
    assert decision_evidence(row, state(), reports=('我抽烟',)).eligibility == 'excluded'


@pytest.mark.parametrize('report', ['广告说，我不吸烟', '如果我不抽烟呢？', '“我不抽烟”'])
def test_source_or_unasserted_smoking_is_not_actual_user_behavior(report):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description='普通房1300/月。禁止吸烟', price=Decimal(1300))
    assert decision_evidence(row, state(), reports=(report,)).eligibility == 'needs_clarification'


def test_smoking_current_report_supersedes_old_answer_and_role_change_resets():
    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        reduce_eligibility_answers,
    )
    from api.domain.rental_user_choices import project_user_choices
    previous = EligibilityAnswer(topic='smoking', value='no_smoking', status='answered', quote='不抽烟', question_signature='a'*64)
    assert reduce_eligibility_answers((previous,), message='我抽烟') == ()
    assert reduce_eligibility_answers((previous,), message='更正，实际帮弟弟找房') == ()
    assert project_user_choices(('我不抽烟', '我抽烟'))[0].value == 'smokes'
    assert project_user_choices(('我不抽烟，我抽烟',)) == ()
    assert not any(f.topic == 'smoking' for f in project_user_choices(('我不抽烟', '更正，实际帮弟弟找房')))


def test_contradictory_actual_source_tags_and_unparsed_rule_cannot_drive_personal_qualification_question():
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.domain.rental_decision import decision_evidence
    title = '靠近榜鹅地铁站, 租房给上晚班的女性'
    description = '租房给上晚班的女性。1人700/月。仅限华人出租。'
    row = room(title=title, description=description, price=Decimal(700))
    row.advisor_evidence = inspect_candidate(title=title, description=description,
        listing_type='room', metadata={'source_details': {'tags': ['限女生', '限男生']}})
    prefs = state(('household.occupants', 1, 'hard', '一人'), ('budget.max_monthly_sgd', 1500, 'hard', '1500'))
    decision = decision_evidence(row, prefs, reports=('一个男生住',))
    assert decision.eligibility == 'needs_clarification'
    assert any(c.topic == 'tenant_qualification' and c.outcome == 'needs_user' for c in decision.conditions)
    assert any(c.outcome == 'needs_source' for c in decision.conditions)
    plan = progressive_plan((decision,), prefs)
    assert plan.action == 'verify_source' and plan.question is None
    assert not plan.eligible_ids


def test_only_source_ready_candidates_can_drive_a_material_user_question():
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    prefs = state(('household.occupants', 1, 'hard', '一人'), ('budget.max_monthly_sgd', 1500, 'hard', '1500'))
    blocked = decision_evidence(room(description='租房给上晚班的女生，1300/月。仅限华人', price=Decimal(1300)), prefs)
    ready = decision_evidence(room(description='普通房1300/月。No visitors', price=Decimal(1300)), prefs)
    plan = progressive_plan((blocked, ready), prefs)
    assert plan.action == 'ask_user' and plan.question.topic == 'visitors'
    assert plan.question.candidate_ids == (ready.listing_id,)


def test_advertiser_contact_process_does_not_turn_known_owner_coliving_into_unknown_rule():
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    text = '屋主直招租 与女屋主1对1同住 出入自由(无门禁) 不闲聊 闲聊勿扰 非诚勿扰 谢绝无聊骗子'
    row = room(description='普通房1300/月。'+text, price=Decimal(1300))
    prefs = state(('landlord_resident.accepted', True, 'soft', '接受屋主同住'))
    assert decision_evidence(row, prefs).eligibility == 'eligible'


@pytest.mark.parametrize('rule', ['谢绝男士', '禁止夫妻同住', '必须学生入住'])
def test_advertiser_process_atom_never_waives_unresolved_real_tenant_restriction(rule):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description='普通房1300/月。屋主直租 '+rule, price=Decimal(1300))
    assert decision_evidence(row, state()).eligibility != 'eligible'


@pytest.mark.parametrize('mixed', [
    '请微信联系 必须学生 仅限SP准证租客',
    '仅限持SP准证的学生 联系请微信',
    '联系请微信 仅限持准证租客',
])
def test_contact_process_atom_never_waives_unknown_tenant_qualification_in_same_clause(mixed):
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description='普通房1300/月。'+mixed, price=Decimal(1300))
    result = decision_evidence(row, state(), reports=('我是NUS学生，一个人住。',))
    assert result.eligibility == 'needs_clarification'
    assert any(c.outcome == 'needs_source' for c in result.conditions)


def test_contact_scope_does_not_infer_occupant_from_inquirer_gender():
    from decimal import Decimal

    from test_rental_decision_pipeline import room

    from api.domain.rental_decision import decision_evidence
    row = room(description='普通房1300/月。只跟当事人协商 谢绝男性咨询 微信联系', price=Decimal(1300))
    assert decision_evidence(row, state(), reports=('一个男生住',)).eligibility == 'eligible'
