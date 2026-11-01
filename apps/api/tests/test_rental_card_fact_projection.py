"""Bounded regression: one source/compatibility ledger, no live verification."""

from uuid import uuid4

import pytest
from test_listing_claims import listing
from test_recommendation_eligibility_projection import accepted_context, build

from api.domain.listing_claims import assess_listing_claims
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_claim_projection import project_rental_claims
from api.domain.rental_decision import RentalCondition, decision_evidence
from api.services.recommendations import RecommendationService


def fixture(text, *, field, topic, quote="", outcome="pass", state=None):
    row = listing(field=field, value=None, status="UNKNOWN").model_copy(
        update={"description": text}
    )
    decision = decision_evidence(row, state or accepted_context())
    # Deliberately conservative boundary inputs retain real source/context
    # identity. A requested pass is never manufactured by this test adapter.
    if outcome != "pass":
        decision = decision.model_copy(update={
            "automatic_route": "excluded_known_conflict" if outcome == "conflict" else "eligible_for_measurement",
            "eligibility": "excluded" if outcome == "conflict" else "needs_clarification",
            "conditions": (
            RentalCondition(
                topic=topic,
                field="description" if quote else field,
                quote=quote,
                span=(text.index(quote), text.index(quote) + len(quote))
                if quote
                else None,
                reference=f"observation:{row.observation_id}:description"
                if quote
                else f"observation:{row.observation_id}:{field}",
                outcome=outcome,
            ),
            ),
        })
    return row, decision


def unproven_visitor_condition(row, fault, *, state=None, **context):
    """Same identity is not proof that the ad states a visitor restriction."""
    condition = RentalCondition(
        topic="visitors",
        outcome="needs_user",
        field="description",
        quote="谢绝访客" if fault != "missing_source" else "",
        span=(0, 4) if fault != "missing_source" else None,
        reference=f"observation:{row.observation_id}:description"
        if fault != "bad_reference"
        else f"observation:{uuid4()}:description",
    )
    base = decision_evidence(row, state or accepted_context(), **context)
    return base.model_copy(update={"automatic_route": "eligible_for_measurement",
        "eligibility": "needs_clarification", "conditions": (condition,)})


@pytest.mark.parametrize("fault", ["bad_quote_span", "bad_reference", "missing_source"])
def test_same_identity_unproven_user_condition_requires_source_first(fault):
    row = listing(field="policy.visitors", value=None, status="UNKNOWN").model_copy(
        update={"description": "普通房。"}
    )
    decision = unproven_visitor_condition(row, fault)
    before = decision.model_dump_json()
    projection = project_rental_claims(row, decision)
    assert projection.terms == ()
    assert projection.decision is decision
    experience, _ = build(
        [row],
        action="preview",
        decisions={row.listing_id: decision},
        inspection=[row.listing_id],
    )
    card = experience.preview[0]
    texts = (
        *card.unknowns,
        card.next_verification,
        *(text for _, text in projection.pending),
    )
    assert not any(
        "已有说明" in text or "尚需你确认" in text or "实际入住者信息" in text
        for text in texts
    )
    assert "来源" in card.next_verification or "广告原文" in card.next_verification
    assert card.satisfied == () and card.why_suitable is None
    assert any("当前是否仍可租" in text for text in card.unknowns)
    assert decision.model_dump_json() == before
    personal, _ = build([row], decisions={row.listing_id: decision})
    assert personal.candidate_count == 0  # No admission change for missing user facts.


@pytest.mark.parametrize(
    "field,topic,text,quote",
    [
        ("policy.visitors", "visitors", "谢绝访客。", "谢绝访客"),
        ("landlord_resident", "landlord_resident", "无屋主同住。", "无屋主"),
        ("cooking_allowed", "cooking", "可以炒菜做饭。", "可以炒菜做饭"),
    ],
)
def test_canonical_literal_fact_not_legacy_missing_normalization(
    field, topic, text, quote
):
    row, decision = fixture(text, field=field, topic=topic, quote=quote)
    before = row.model_dump_json(), decision.model_dump_json()
    card = RecommendationService._candidate(row, None, source_only=True, decision=decision)
    # The original rules-only source has no applicable household monthly proof.
    # Literal truth survives as source-only evidence, not personal satisfaction.
    assert card.satisfied == () and card.why_suitable is None
    assert any(quote in fact for fact in card.unknowns)
    assert not any(
        "尚无" in fact and ("访客" in fact or "屋主" in fact or "做饭" in fact)
        for fact in card.unknowns
    )
    assert "来源适用范围" in card.next_verification
    assert "现有资料尚无" not in card.next_verification
    assert (row.model_dump_json(), decision.model_dump_json()) == before


@pytest.mark.parametrize("text,quote", [("谢绝访客。", "谢绝访客"),
    ("无屋主同住。", "无屋主"), ("可以炒菜做饭。", "可以炒菜做饭")])
def test_coherent_personal_source_fact_keeps_current_availability_next(text, quote):
    from api.domain.rental_candidate_evidence import inspect_candidate
    row = listing().model_copy(update={"description": "普通房，单人900/月。" + text})
    row = row.model_copy(update={"screening": row.screening.model_copy(update={"decisions": ()}),
        "advisor_evidence": inspect_candidate(title=row.title, description=row.description,
            listing_type="room", metadata={})})
    decision = decision_evidence(row, accepted_context(), reports=("我不带访客。",))
    assert decision.eligibility == "eligible"
    card = RecommendationService._candidate(row, None, decision=decision)
    assert any(quote in fact for fact in card.satisfied)
    assert "当前可租状态" in card.next_verification
    assert "现有资料尚无" not in card.next_verification


@pytest.mark.parametrize(
    "text", ["租期12或24个月。", "最短租期1年。", "minimum lease 1 year。"]
)
def test_lease_source_alternatives_and_bounds_are_not_false_missing(text):
    row, decision = fixture(
        text,
        field="lease.term",
        topic="required_source_evidence",
        outcome="needs_source",
    )
    claims = assess_listing_claims(row, decision)
    assert any(text.rstrip("。") in fact for fact in claims.comparisons)
    assert not any(
        "租期尚无" in fact or "租期尚缺少" in fact for fact in claims.unknowns
    )
    assert any("兼容性仍待核实" in fact for fact in claims.unknowns)
    assert "当前是否仍可租" in claims.unknowns[0]


@pytest.mark.parametrize("outcome", ["needs_user", "needs_source", "conflict"])
def test_known_source_terms_do_not_erase_compatibility_or_promote_source_only(outcome):
    row, decision = fixture(
        "No visitors allowed。",
        field="policy.visitors",
        topic="visitors",
        quote="No visitors",
        outcome=outcome,
    )
    result, _ = build(
        [row],
        action="preview",
        decisions={row.listing_id: decision},
        inspection=[row.listing_id],
    )
    card = result.preview[0]
    assert card.satisfied == () and card.why_suitable is None
    assert any("No visitors" in fact for fact in card.unknowns)
    assert any("仅按明确要求" in fact for fact in card.unknowns)
    # v8: source inspection cannot ask current-user qualification or narrate
    # user incompatibility, regardless of the underlying admission outcome.
    assert "来源适用范围" in card.next_verification
    assert not any(
        "尚需你确认" in text or "与当前入住要求冲突" in text
        for text in (*card.satisfied, *card.tradeoffs, *card.unknowns,
                     card.next_verification)
    )
    assert card.listing.screening.decisions == ()
    assert card.listing.match_reasons == ()


def test_missing_ensuite_remains_missing_source_not_user():
    row, decision = fixture(
        "普通房。",
        field="private_bathroom",
        topic="private_bathroom",
        outcome="needs_source",
        state=PreferenceState(values=(PreferenceValue(field="private_bathroom.required", value=True,
            strength="hard", source_message_id="user", evidence_text="必须独卫"),)),
    )
    card = RecommendationService._candidate(row, None, decision=decision)
    assert any("独立卫生间尚缺少" in text for text in card.unknowns)
    assert "来源方核实" in card.next_verification
    assert not any("尚需你确认" in text for text in card.unknowns)


def test_body_tag_restriction_and_light_scope_are_not_blanket_positive():
    from api.domain.rental_candidate_evidence import SourceTagEvidence

    row, decision = fixture(
        "不可以煮（杯面OK）。",
        field="cooking_allowed",
        topic="cooking",
        quote="不可以煮",
        outcome="conflict",
    )
    row = row.model_copy(
        update={
            "advisor_evidence": row.advisor_evidence.model_copy(
                update={
                    "source_tags": (SourceTagEvidence(quote="可煮", field="tags.0"),)
                }
            )
        }
    )
    card = RecommendationService._candidate(
        row, None, source_only=True, decision=decision
    )
    assert any("不可以煮" in text for text in (*card.unknowns, *card.tradeoffs))
    assert any("可煮" in text for text in (*card.unknowns, *card.tradeoffs))
    assert any("冲突" in text for text in card.tradeoffs)
    assert not set(card.tradeoffs).intersection(card.unknowns)
    assert card.next_verification not in card.tradeoffs
    assert card.satisfied == ()
    light, light_decision = fixture(
        "只能小煮。",
        field="cooking_allowed",
        topic="cooking",
        quote="只能小煮",
        outcome="needs_user",
    )
    assert any(
        "只能小煮" in fact
        for fact in project_rental_claims(light, light_decision).facts
    )


@pytest.mark.parametrize("key", ["listing_id", "observation_id"])
def test_foreign_decision_never_supplies_source_terms_or_compatibility(key):
    row, decision = fixture("普通房。", field="policy.visitors", topic="visitors")
    foreign = decision.model_copy(
        update={
            key: str(uuid4()),
            "conditions": (
                RentalCondition(
                    topic="visitors",
                    outcome="pass",
                    field="description",
                    quote="No visitors",
                    span=(0, 11),
                    reference=f"observation:{row.observation_id}:description",
                ),
            ),
        }
    )
    projection = project_rental_claims(row, foreign)
    assert projection.decision is None and projection.facts == ()
    assert not projection.owns_field("policy.visitors")


def test_source_only_known_auxiliary_policies_and_persisted_roundtrip():
    from api.domain.recommendations import RecommendationExperience

    state = accepted_context().model_copy(update={'values': (*accepted_context().values,
        PreferenceValue(field='private_bathroom.required', value=True, strength='hard',
            source_message_id='user-private-bath', evidence_text='必须有独立卫生间'))})
    row, decision = fixture(
        "无屋主。可以做饭。租期12或24个月。",
        field="private_bathroom",
        topic="private_bathroom",
        state=state,
    )
    experience, session = build(
        [row],
        action="preview",
        decisions={row.listing_id: decision},
        inspection=[row.listing_id],
        state=state,
    )
    restored = RecommendationExperience.model_validate(
        session.add.call_args.args[0].response_payload
    )
    assert restored.preview == experience.preview
    facts = "\n".join(restored.preview[0].unknowns)
    assert all(
        term in facts
        for term in ("无屋主", "可以做饭", "12或24个月", "独立卫生间尚缺少")
    )


def test_stale_advisor_criteria_cannot_recreate_false_source_unknown():
    from api.domain.candidate_evaluation import CandidateEvaluation

    row, decision = fixture(
        "可以做饭。", field="cooking_allowed", topic="cooking", quote="可以做饭"
    )
    row = row.model_copy(
        update={
            "advisor_evaluation": CandidateEvaluation(
                listing_id=row.listing_id,
                preference_revision=1,
                catalog_revision="test",
                group="needs_verification",
                criteria=(
                    {
                        "criterion": "cooking.required",
                        "result": "unknown",
                        "severity": "hard",
                        "importance": "primary",
                        "reason_code": "MISSING",
                        "freshness": "unknown",
                    },
                ),
            )
        }
    )
    card = RecommendationService._candidate(row, None, decision=decision)
    assert "做饭" not in card.next_verification
    assert any("可以做饭" in term for term in card.satisfied)
    assert not any("做饭政策尚无" in term for term in card.unknowns)


def test_multi_room_terms_remain_source_quotes_not_selected_room_facts():
    row, decision = fixture(
        "普通房不可煮，另外主人房可以做饭。",
        field="cooking_allowed",
        topic="cooking",
        quote="可以做饭",
        outcome="needs_source",
    )
    projection = project_rental_claims(row, decision)
    assert projection.terms
    assert all(term.scope == "unresolved_offer" for term in projection.terms)
    assert all("具体房间归属待核实" in fact for fact in projection.facts)
    assert any("适用范围" in text for _, text in projection.pending)


def test_real_canonical_decision_and_legacy_screening_share_raw_fact():
    from api.domain.preferences import PreferenceState, PreferenceValue
    from api.domain.rental_decision import decision_evidence

    row = listing(field="cooking_allowed", value=None, status="UNKNOWN").model_copy(
        update={"description": "普通房，可以做饭。"}
    )
    state = PreferenceState(
        values=(
            PreferenceValue(
                field="cooking.required",
                value=True,
                strength="hard",
                source_message_id="user",
                evidence_text="必须能正常做晚饭",
            ),
        )
    )
    decision = decision_evidence(row, state)
    assert any(
        c.topic == "cooking" and c.outcome == "pass" for c in decision.conditions
    )
    card = RecommendationService._candidate(row, None, decision=decision)
    assert any("可以做饭" in term for term in card.satisfied)
    assert not any("做饭政策尚无" in term for term in card.unknowns)


def test_decision_tool_card_uses_exact_same_canonical_assessment_once():
    from unittest.mock import Mock

    from api.services.conversation_tools import ConversationTools

    row, decision = fixture(
        "谢绝访客。", field="policy.visitors", topic="visitors", quote="谢绝访客"
    )
    tools = ConversationTools.__new__(ConversationTools)
    tools.decision = Mock(return_value=decision)
    card = tools.decision_card(row, detail=True)
    tools.decision.assert_called_once_with(row)
    assert card["rental_decision"] == decision.model_dump(mode="json")
    assert card["claim_assessment"] == assess_listing_claims(row, decision).model_dump(
        mode="json"
    )
    assert any("谢绝访客" in text for text in card["claim_assessment"]["comparisons"])
    assert not any(
        "访客要求尚无" in text for text in card["claim_assessment"]["unknowns"]
    )


@pytest.mark.parametrize(
    "quote", ["  可以做饭  ", "\t无屋主同住 ", "  租期12或24个月  "]
)
def test_exact_whitespace_and_tag_occurrences_survive_projection_json_roundtrip(quote):
    import json
    from dataclasses import asdict

    from api.domain.preferences import PreferenceState
    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.domain.rental_decision import decision_evidence

    row = listing().model_copy(
        update={
            "title": "普通房",
            "description": "  最短租期1年  。",
            "advisor_evidence": inspect_candidate(
                title="普通房",
                description="  最短租期1年  。",
                listing_type="room",
                metadata={"source_details": {"tags": [quote]}},
            ),
        }
    )
    projection = project_rental_claims(row, decision_evidence(row, PreferenceState()))
    sources = {
        "title": row.title,
        "description": row.description,
        **{tag.field: tag.quote for tag in row.advisor_evidence.source_tags},
    }
    retained = json.loads(
        json.dumps([asdict(term) for term in projection.terms], ensure_ascii=False)
    )
    assert any(term["quote"] == quote for term in retained)
    for term in retained:
        assert sources[term["field"]][slice(*term["span"])] == term["quote"]
        assert term["reference"] == f"observation:{row.observation_id}:{term['field']}"
