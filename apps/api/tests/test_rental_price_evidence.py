"""One source-local price authority across admission, validation and rendering."""
from decimal import Decimal
from itertools import permutations

import pytest
from test_rental_decision_pipeline import room
from test_rental_progressive_contract import state

from api.domain.rental_decision import decision_evidence, reported_roommate
from api.domain.rental_price_evidence import (
    compatible_monthly_price_proofs,
    source_monthly_price_proofs,
    source_proofs,
)


def household(party=1):
    return state(("household.occupants", party, "hard", "入住人数明确"),
        ("budget.max_monthly_sgd", 1500, "hard", "预算1500"),
        ("landlord_resident.accepted", True, "soft", "接受屋主同住"))


def test_local_month_quote_survives_unrelated_no_couple_whole_parser_omission():
    row = room(title="Common room", description="$1300/month, Living with 1:1 Female Landlord - NO Couple Room", price=Decimal(1300))
    assert row.advisor_evidence.advertised_offers == ()
    proofs = compatible_monthly_price_proofs(row, occupants=1, amount=1300)
    assert {(p.amount, p.room, p.occupants) for p in proofs} == {(Decimal(1300), "common", None)}
    assert decision_evidence(row, household()).price_status == "comparable"
    assert decision_evidence(row, household()).eligibility == "eligible"
    for proof in proofs:
        assert proof.quote and proof.period_basis == "explicit_month"
        for span in proof.source_spans:
            assert getattr(row, span.field)[span.start:span.end] == span.quote
    from api.services.rental_price_validation import source_proofs as legacy
    assert tuple(legacy(row)) == tuple(source_proofs(row))


@pytest.mark.parametrize("description", ["普通房1300", "每人600/月", "押金1300/月", "租金1000-1500/月"])
def test_normalization_and_non_rent_amounts_cannot_replace_raw_monthly_evidence(description):
    row = room(description=description, price=Decimal(1300))
    assert not compatible_monthly_price_proofs(row, occupants=1, amount=1300)
    result = decision_evidence(row, household())
    assert result.comparable_monthly_total is None and result.eligibility == "needs_clarification"


def test_one_rooms_period_does_not_qualify_a_different_bare_offer():
    row = room(description="小房S$980/月，普通房S$1180", price=Decimal(1180))
    assert {(p.amount, p.room) for p in source_monthly_price_proofs(row)} == {(Decimal(980), "small")}
    assert decision_evidence(row, household()).comparable_monthly_total is None


@pytest.mark.parametrize("party,description", [(1, "两个人住1200一个月"), (2, "一个人住1200一个月")])
def test_shared_price_contract_requires_actual_party(party, description):
    row = room(description=description, price=Decimal(1200))
    assert not compatible_monthly_price_proofs(row, occupants=party, amount=1200)
    assert decision_evidence(row, household(party)).price_status == "party_or_period_unknown"


def test_document_monthly_context_has_independent_exact_context_span():
    row = room(description="一人住1200。一月房租一付。", price=Decimal(1200))
    proofs = source_monthly_price_proofs(row)
    assert proofs and all(p.period_basis == "document_monthly_context" for p in proofs)
    assert any(p.period_context == "一月房租" for p in proofs)
    for proof in proofs:
        assert len(proof.source_spans) >= 2
        assert all(getattr(row, s.field)[s.start:s.end] == s.quote for s in proof.source_spans)


@pytest.mark.parametrize("words", list(permutations(("现在", "实际", "是"))))
def test_actual_time_copula_prefixes_compose_without_place_specific_forms(words):
    message = "".join(words) + "两位女生同住一个房间"
    assert reported_roommate((message,)) == "female"


@pytest.mark.parametrize("message", ["广告说现在实际是两位女生同住一个房间", "如果现在实际是两位女生同住一个房间呢？",
    '“现在实际是两位女生同住一个房间”', "房东现在实际是女生，一个人住", "不是现在实际是两位女生同住一个房间"])
def test_actual_wrappers_do_not_remove_actor_quote_or_hypothesis_fences(message):
    assert reported_roommate((message,)) is None


@pytest.mark.parametrize("message", ["现在实际是两位女生同住吗", "一个男生独住单间么", "我是女生吗"])
def test_occupant_question_without_question_mark_still_is_not_a_fact(message):
    assert reported_roommate((message,)) is None
