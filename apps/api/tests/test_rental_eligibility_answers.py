"""Bare replies obtain meaning only from an immediate owned question."""
import pytest
from test_rental_decision_pipeline import room
from test_rental_progressive_contract import decision, state

from api.domain.preferences import PreferenceState
from api.domain.rental_decision import decision_evidence
from api.domain.rental_eligibility_answers import (
    EligibilityAnswer,
    bind_eligibility_answer,
    reduce_eligibility_answers,
)
from api.domain.rental_progressive import progressive_plan

SIG = "a" * 64


def bind(message, topic="occupant_gender", owned=True):
    return bind_eligibility_answer(message, topic=topic, question_signature=SIG, question_owned=owned)


@pytest.mark.parametrize("message", ["男生", "女生", "可以", "不需要", "不方便回答"])
def test_unowned_question_cannot_infer_a_user_fact(message):
    assert bind(message, owned=False) is None


@pytest.mark.parametrize("message", ['“男生”', 'Someone said "female"', "假设我是男生", "如果是女生呢", "不是女生", "女生？", "我朋友说女生", "男生和女生"])
def test_quote_hypothesis_negation_and_uncertain_response_not_closed_answer(message):
    assert bind(message) is None


def test_bare_gender_preserves_actual_verbatim_evidence_not_invented_self_sentence():
    answer = bind("女生。")
    assert answer.value == "female" and answer.quote == "女生。"
    assert answer.question_signature == SIG
    row = room(description="限女生", price=1300)
    assert decision_evidence(row, PreferenceState(), eligibility_answers=(answer,)).eligibility == "eligible"
    assert decision_evidence(row, PreferenceState(), reports=("我是男生",), eligibility_answers=(answer,)).eligibility == "excluded"


@pytest.mark.parametrize("topic", ["landlord_resident", "visitors", "overnight_visitors"])
def test_yes_is_acceptance_of_specific_question_not_generic_property_permission(topic):
    answer = bind("可以接受", topic)
    assert answer.value == "accept_restriction" and answer.topic == topic
    assert bind("可以接受", "occupant_gender") is None
    assert bind("可以接受", "cooking") is None
    assert bind("可以接受", "tenant_qualification") is None


@pytest.mark.parametrize("topic,source", [("landlord_resident", "与屋主同住"), ("visitors", "禁止访客"), ("overnight_visitors", "No overnight guests")])
def test_scoped_acceptance_and_refusal_change_only_the_corresponding_rule(topic, source):
    row = room(description=source, price=1300)
    yes, no = bind("接受", topic), bind("不接受", topic)
    assert decision_evidence(row, PreferenceState(), eligibility_answers=(yes,)).eligibility == "eligible"
    assert decision_evidence(row, PreferenceState(), eligibility_answers=(no,)).eligibility == "excluded"
    gender = bind("女生")
    assert decision_evidence(row, PreferenceState(), eligibility_answers=(gender,)).eligibility == "needs_clarification"


def test_typed_preference_changes_override_earlier_bound_acceptance():
    row = room(description="与屋主同住", price=1300)
    reject = state(("landlord_resident.accepted", False, "hard", "不要与屋主同住"))
    assert decision_evidence(row, reject, eligibility_answers=(bind("接受", "landlord_resident"),)).eligibility == "excluded"


@pytest.mark.parametrize("reply,expected", [("正常做饭", "excluded"), ("小煮", "eligible"), ("不需要", "eligible")])
def test_cooking_enum_is_not_silently_a_property_fact(reply, expected):
    row = room(description="只能小煮", price=1300)
    answer = bind(reply, "cooking")
    assert decision_evidence(row, PreferenceState(), eligibility_answers=(answer,)).eligibility == expected
    if reply != "不需要":
        unknown = room(description="房间出租", price=1300)
        assert decision_evidence(unknown, PreferenceState(), eligibility_answers=(answer,)).eligibility == "needs_clarification"


def test_answered_normal_cooking_uses_real_source_permission_without_fabricated_preference():
    row = room(description="可以做饭", price=1300)
    prefs = PreferenceState()
    assert decision_evidence(row, prefs, eligibility_answers=(bind("正常", "cooking"),)).eligibility == "eligible"
    assert prefs.values == ()


def test_role_change_removes_old_occupant_answers_but_not_independent_living_choices():
    old = (bind("女生"), bind("接受", "landlord_resident"))
    reduced = reduce_eligibility_answers(old, message="更正，不是我住，是替妹妹找房")
    assert [a.topic for a in reduced] == ["landlord_resident"]
    assert reduce_eligibility_answers(old, message="如果替妹妹找房呢？") == old


def test_persisted_decline_suppresses_topic_across_budget_and_rule_changes():
    declined = bind("不方便回答")
    prefs = state(("budget.max_monthly_sgd", 1400, "hard", "预算1400"))
    first = progressive_plan([decision("限女生")], prefs, eligibility_answers=(declined,))
    assert first.question is None
    other = progressive_plan([decision("限男生")], prefs, eligibility_answers=(declined,))
    assert other.question is None and other.needs_clarification_ids
    assert declined.value is None


def test_closed_answer_record_rejects_value_fabrication_and_malformed_question():
    with pytest.raises(ValueError):
        EligibilityAnswer(topic="occupant_gender", value="Chinese", status="answered", quote="女生", question_signature=SIG)
    assert bind_eligibility_answer("女生", topic="occupant_gender", question_signature="bad", question_owned=True) is None


def test_explicit_other_actual_occupant_resets_previous_person_and_habit_answers():
    old = (bind('女生'), bind('没有宠物', 'pets'), bind('不抽烟', 'smoking'), bind('接受', 'landlord_resident'))
    reduced = reduce_eligibility_answers(old, message='实际入住的是弟弟，一个男生')
    assert [a.topic for a in reduced] == ['landlord_resident']
    assert all(a in old for a in reduced)  # Never fabricate a new bound reply.


@pytest.mark.parametrize('message', [
    '预算改为1400',
    '实际入住的是弟弟，一个男生，不是弟弟住',
    '广告说，实际入住的是弟弟，一个男生',
    '假设实际入住的是弟弟，一个男生呢？',
    '“实际入住的是弟弟，一个男生”',
])
def test_unowned_or_negated_actual_target_never_triggers_role_answer_reset(message):
    old = (bind('女生'), bind('没有宠物', 'pets'), bind('不抽烟', 'smoking'))
    assert reduce_eligibility_answers(old, message=message) == old
