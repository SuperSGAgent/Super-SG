"""Pure purpose/evidence counterexamples; no DB, model or provider calls."""

from decimal import Decimal
from uuid import uuid4

import pytest
from test_listing_claims import listing
from test_recommendation_eligibility_projection import build

from api.domain.listing_claims import assess_listing_claims
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import SourceTagEvidence
from api.domain.rental_claim_projection import project_rental_claims, source_clauses
from api.domain.rental_decision import decision_evidence
from api.domain.rental_price_evidence import compatible_monthly_price_proofs
from api.services.recommendations import RecommendationService


def advert(text, *, tags=()):
    row = listing(field="max_occupants", value=2).model_copy(update={
        "description": text, "monthly_rent_sgd": Decimal(1200),
        "max_occupants": 2, "cooking_allowed": True,
    })
    return row.model_copy(update={
        "advisor_evidence": row.advisor_evidence.model_copy(update={
            "source_tags": tuple(SourceTagEvidence(
                field=f"normalization_metadata.source_details.tags.{i}", quote=tag,
            ) for i, tag in enumerate(tags)),
        }),
    })


def own_decision(row):
    state = PreferenceState.model_validate({"values": [
        {"field": "household.occupants", "value": 1, "strength": "hard",
         "source_message_id": "m1", "evidence_text": "一个人"},
        {"field": "cooking.required", "value": True, "strength": "hard",
         "source_message_id": "m1", "evidence_text": "需要小煮"},
    ]})
    return decision_evidence(row, state, reports=("我自己住，男生。",))


def all_card_text(card):
    return "\n".join((*card.satisfied, *card.tradeoffs, *card.unknowns,
                      card.next_verification or "", card.why_suitable or ""))


@pytest.mark.parametrize("with_decision", [True, False])
def test_inspection_never_relables_compatibility_or_min_occupancy_as_party_price(with_decision):
    row = advert("两个人住1200一个月，可以炒菜做饭，没有房东。")
    decision = own_decision(row) if with_decision else None
    before = row.model_dump_json()
    claims = assess_listing_claims(row, decision, source_only=True)
    assert claims.comparisons == ()
    card = RecommendationService._candidate(
        row, None, source_only=True, decision=decision,
    )
    text = all_card_text(card)
    assert "两个人住1200一个月" in text and "正文" in text
    assert "description" not in text
    assert not any(word in text for word in ("与比较条件相符", "符合你的", "比预算", "尚需你确认"))
    assert card.satisfied == () and card.why_suitable is None
    assert card.route_evidence_id is None and card.route_queried_at is None
    assert not card.listing.screening.decisions
    assert not card.listing.match_reasons and not card.listing.ranking_components
    assert card.listing.advisor_evaluation is None
    assert card.listing.deterministic_score == 0
    assert card.listing.description == row.description
    if with_decision:
        assert card.listing.monthly_rent_sgd is None
    assert row.model_dump_json() == before


@pytest.mark.parametrize("body,tag,topic", [
    ("不可以煮（杯面OK）。", "可煮", "cooking"),
    ("没有房东。", "屋主同住", "landlord_resident"),
    ("只限一位女性。", "限男生", "occupant_gender"),
])
def test_source_contradictions_have_explicit_state_and_both_occurrence_attributions(body, tag, topic):
    row = advert(body, tags=(tag,))
    decision = own_decision(row)
    projection = project_rental_claims(row, decision)
    claims = projection.for_purpose("source_inspection")
    conflicts = [c for c in claims if c.kind == "source_conflict_diagnostic"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert "来源表述冲突" in conflict.text
    assert "正文" in conflict.text and "来源标签" in conflict.text
    assert "description" not in conflict.text and "tags.0" not in conflict.text
    assert body.rstrip("。") in conflict.text and tag in conflict.text
    assert all(e.reference.startswith(f"observation:{row.observation_id}:")
               for e in conflict.evidence)
    assert {e.field for e in conflict.evidence} == {
        "description", "normalization_metadata.source_details.tags.0",
    }
    assert not any(c.kind == "source_fact" and any(e.topic == topic for e in c.evidence)
                   for c in claims)
    card = RecommendationService._candidate(row, None, source_only=True, decision=decision)
    assert card.tradeoffs == (conflict.text,)
    slots = projection.source_inspection_slots()
    assert all(c.kind == "source_fact" for c in slots.facts)
    assert all(c.kind == "source_conflict_diagnostic" for c in slots.conflicts)
    assert set(slots.facts).isdisjoint(slots.conflicts)
    assert set(slots.facts) | set(slots.conflicts) == set(claims)
    assert conflict.text not in card.unknowns
    assert card.next_verification == slots.next_action
    assert conflict.text != card.next_verification
    assert body.rstrip("。") not in card.next_verification and tag not in card.next_verification
    assert sum(text == conflict.text for text in (
        *card.satisfied, *card.tradeoffs, *card.unknowns, card.next_verification,
    )) == 1
    # Tool evidence can retain the full diagnostic; its final-card owner is
    # typed tradeoffs, not a filtered string copied out of claim_assessment.
    assert conflict.text in assess_listing_claims(row, decision, source_only=True).unknowns
    assert "与当前入住要求冲突" not in all_card_text(card)
    if topic == "cooking":
        assert card.listing.cooking_allowed is None
        assert card.listing.field_statuses["cooking_allowed"] == "AMBIGUOUS"
    assert row.cooking_allowed is True


def test_purpose_filters_are_typed_and_personal_admission_remains_closed():
    row = advert("不可以煮。只限一位女性。", tags=("可煮",))
    decision = own_decision(row)
    before = decision.model_dump_json()
    projection = project_rental_claims(row, decision)
    assert all(c.kind != "compatibility" for c in projection.for_purpose("source_inspection"))
    assert any(c.kind == "compatibility" for c in projection.for_purpose("personal_comparison"))
    assert RecommendationService._project_listing(
        row, decision, source_only=False, allow_source_pending=True,
    ) is None
    assert decision.model_dump_json() == before


def test_foreign_decision_cannot_inject_source_quote_or_compatibility():
    row = advert("租期一年。冷气晚上开8小时，小煮每次30分钟。")
    foreign = own_decision(row).model_copy(update={"observation_id": str(uuid4())})
    projection = project_rental_claims(row, foreign)
    assert projection.decision is None
    card = RecommendationService._candidate(row, None, source_only=True, decision=foreign)
    text = all_card_text(card)
    assert "8小时" in text and "30分钟" in text and "一年" in text
    assert "符合" not in text


def test_final_snapshot_nested_listing_and_four_slots_share_source_purpose():
    row = advert("两个人住1200一个月，不可以煮，租期一年。", tags=("可煮",))
    decision = own_decision(row)
    experience, session = build(
        [row], action="preview", decisions={row.listing_id: decision},
        inspection=[row.listing_id], state=decision.assessment_context.state,
    )
    payload = session.add.call_args.args[0].response_payload
    assert payload == experience.json_payload()
    for item in (payload["preview"][0]["listing"], payload["search_result"]["listings"][0]):
        assert item["screening"]["decisions"] == []
        assert item["screening"]["overall_hard_outcome"] == "UNKNOWN"
        assert item["monthly_rent_sgd"] is None
        assert not item["match_reasons"] and not item["hard_failure_reasons"]
        assert item["description"] == row.description
    assert "与比较条件相符" not in str(payload["preview"])
    assert not payload["confirmed_matches"]


@pytest.mark.parametrize("source,expected", [
    ("1人：$1,200/月 • 2人：$1,500/月，不可煮。",
     ["1人：$1,200/月 • 2人：$1,500/月", "不可煮"]),
    ("Rent,$12,345,678.90/month, no visitors;12个月。",
     ["Rent", "$12,345,678.90/month", " no visitors", "12个月"]),
    ("  $1,300 月租 (单人房间, 只限一位女性)\n8小时",
     ["  $1,300 月租 (单人房间", " 只限一位女性)", "8小时"]),
    ("$1,200, no cooking, $2,300/月", ["$1,200", " no cooking", " $2,300/月"]),
    ("1,200,500/月，另一价900/月", ["1,200,500/月", "另一价900/月"]),
    ("12,34,567/月，1234,567/月", ["12,34,567/月", "1234,567/月"]),
    ("1人$1,20/月，不可煮", ["1人$1,20/月", "不可煮"]),
    ("$1，200/月，租期一年", ["$1，200/月", "租期一年"]),
    ("，,；;\n", []),
])
def test_source_numeric_grouping_and_clause_spans_share_unmodified_authority(source, expected):
    clauses = tuple(source_clauses(source))
    assert [c.group() for c in clauses] == expected
    assert all(source[slice(*c.span())] == c.group() for c in clauses)


def test_both_projection_purposes_use_same_grouped_policy_clause_occurrence():
    # An amount in a policy clause must stay coherent in normal advertised
    # terms too, not only source-inspection price facts.
    text = " 可以做饭但每月需付$1,200服务费 ，无屋主同住。"
    row = advert(text)
    projection = project_rental_claims(row, own_decision(row))
    clause = next(c for c in source_clauses(text) if "$1,200" in c.group())
    normal = next(t for t in projection.terms
                  if t.topic == "cooking" and t.span == clause.span())
    source = next(t for t in projection.source_terms if t.topic == "cooking")
    assert normal.quote == source.quote == clause.group()
    assert normal.span == source.span == clause.span()
    assert any("$1,200服务费" in fact for fact in projection.facts)
    assert any("$1,200服务费" in c.text
               for c in projection.for_purpose("source_inspection"))


@pytest.mark.parametrize("amount", ["$1,20", "$12,34,567", "$1234,567"])
def test_malformed_numeric_source_is_not_a_fragment_or_compatibility_price(amount):
    text = f"1人{amount}/月，不可以煮。"
    row = advert(text)
    projection = project_rental_claims(row, own_decision(row))
    claims = projection.for_purpose("source_inspection")
    price_terms = [t for c in claims for t in c.evidence if t.topic == "报价及人数"]
    assert len(price_terms) == 1
    assert price_terms[0].quote == f"1人{amount}/月"
    assert text[slice(*price_terms[0].span)] == price_terms[0].quote
    assert all(c.kind != "compatibility" for c in claims)
    assert compatible_monthly_price_proofs(row, occupants=1) == ()
    card = RecommendationService._candidate(row, None, source_only=True, decision=own_decision(row))
    assert amount in all_card_text(card)
    assert card.listing.description == text
