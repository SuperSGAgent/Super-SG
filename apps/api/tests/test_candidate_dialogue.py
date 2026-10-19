"""SPEC-046 behavioural contracts: inventory changes decisions, not user facts."""

import json
from decimal import Decimal

from test_rental_advisor_dialogues import complete, inventory
from test_rental_language_compatibility import parse

from api.domain.candidate_dialogue import candidate_facets, question_plan
from api.domain.normalization import FieldStatus
from api.domain.preferences import AskedQuestion, PreferenceAcknowledgement
from api.domain.preferences import PreferenceField as F
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.services.rental_advisor import advisor_prompt, choose_decision
from api.services.rental_search import search_request_for_preferences


def shaped(
    *,
    prices=(1000, 1000),
    privacy=("private_room", "private_room"),
    bathroom=(None, None),
):
    result = inventory(*(["primary"] * len(prices)))
    return result.model_copy(
        update={
            "listings": tuple(
                row.model_copy(
                    update={
                        "monthly_rent_sgd": Decimal(price),
                        "advisor_evidence": CandidateEvidence(
                            monthly_status="verified", privacy=room
                        ),
                        "private_bathroom": bath,
                        "field_statuses": {
                            "monthly_rent_sgd": FieldStatus.PRESENT,
                            "private_bathroom": FieldStatus.PRESENT
                            if bath is not None
                            else FieldStatus.MISSING,
                        },
                    }
                )
                for row, price, room, bath in zip(
                    result.listings, prices, privacy, bathroom, strict=True
                )
            )
        }
    )


def test_actual_candidate_differences_change_essential_question_order():
    state = parse("NUS租房间")
    privacy = question_plan(
        state, "NUS租房间", shaped(privacy=("private_room", "bedspace"))
    )
    budget = question_plan(state, "NUS租房间", shaped(prices=(1000, 3500)))
    assert privacy.questions[0].field == F.RENTAL_PRIVACY
    assert budget.questions[0].field == F.BUDGET_MAX_MONTHLY_SGD
    assert privacy.signature != budget.signature


def test_optional_question_requires_relevance_and_known_split():
    state = complete()
    varied = shaped(bathroom=(True, False))
    assert not question_plan(state, "谢谢", varied).questions
    assert (
        question_plan(state, "卫生间我在考虑", varied).questions[0].field
        == F.PRIVATE_BATHROOM_REQUIRED
    )
    assert not question_plan(state, "卫生间我在考虑", shaped()).questions
    assert not question_plan(
        state, "卫生间我在考虑", shaped(bathroom=(True, True))
    ).questions


def test_known_flexible_and_declined_are_not_reasked():
    for status in ("flexible", "declined"):
        state = complete()
        state.consultation.acknowledgements = (
            PreferenceAcknowledgement(
                field=F.PRIVATE_BATHROOM_REQUIRED,
                status=status,
                source_message_id="u",
                evidence_text="卫生间都可以",
            ),
        )
        assert not question_plan(
            state, "卫生间", shaped(bathroom=(True, False))
        ).questions
    state = parse("可以没有独立卫生间", complete())
    assert not question_plan(state, "卫生间", shaped(bathroom=(True, False))).questions


def test_noop_revision_does_not_reset_semantic_question_history():
    state = parse("NUS租房间")
    result = shaped()
    plan = question_plan(state, "租房间", result)
    state.consultation.question_history = (
        AskedQuestion(field=plan.questions[0].field, context_signature=plan.signature),
    )
    state.revision += 1
    second = question_plan(state, "租房间", result)
    assert second.signature == plan.signature
    assert not second.questions or second.questions[0].field != plan.questions[0].field


def test_no_hidden_identifiers_addresses_titles_or_prices_in_model_context():
    result = shaped(prices=(1234, 5678))
    text = advisor_prompt(complete(), "谢谢", result, ())
    payload = json.loads(text)
    for row in result.listings:
        for value in (
            str(row.listing_id),
            str(row.observation_id),
            row.title,
            row.address,
            str(row.monthly_rent_sgd),
        ):
            assert value not in text
    assert payload["candidate_aggregates"]["evaluated_count"] == 2
    assert payload["schema"]["properties"]["candidate_ids"]["maxItems"] == 0


def test_total_three_cards_includes_soft_alternatives_and_complete_same_turn():
    state = complete()
    result = inventory("primary", "alternative", "alternative", "alternative")
    decision = choose_decision(state, "谢谢", result)
    assert decision.action == "recommend"
    assert len(decision.candidate_ids) == 3
    assert not decision.questions


def test_degraded_extraction_never_recommends_on_potentially_stale_intent():
    for status in ("rules", "unparsed"):
        decision = choose_decision(
            complete(), "改条件", inventory("primary"), extraction_status=status
        )
        assert decision.action == "advise"
        assert not decision.candidate_ids
        assert "EXTRACTION_REQUIRES_VERIFICATION" in decision.reason_codes


def test_destination_is_not_hard_residential_exclusion_or_commute_proof():
    request = search_request_for_preferences(parse("NUS附近，独立普通房，预算1500"))
    assert request.destination_anchors == ("NUS",)
    assert not request.locations
    assert not request.soft_locations
    assert request.limit == 50


def test_listing_unknowns_stay_unknown_in_facets():
    result = shaped()
    facets = candidate_facets(result)
    assert facets.dimensions[F.PRIVATE_BATHROOM_REQUIRED.value] == {"unknown": 2}
    decision = choose_decision(complete(), "谢谢", inventory("pending"))
    assert not decision.questions
    assert "房源" in decision.summary


def test_explicit_room_optional_fallback_preserves_other_facts_and_cancels_alias():
    from api.domain.preferences import PreferenceValue

    state = complete()
    state.values += (
        PreferenceValue(
            field=F.POLICY_COOKING,
            value="需要大煮",
            strength="hard",
            source_message_id="old",
            evidence_text="需要大煮",
        ),
    )
    updated = parse("做饭不是必须，可以没有独立卫生间，没有屋主", state)
    actual = {v.field: v.value for v in updated.values}
    assert actual[F.COOKING_REQUIRED] is False
    assert actual[F.PRIVATE_BATHROOM_REQUIRED] is False
    assert actual[F.LANDLORD_RESIDENT_ACCEPTED] is False
    assert F.POLICY_COOKING not in actual
    assert actual[F.BUDGET_MAX_MONTHLY_SGD] == 1500


def test_school_only_model_area_is_canonical_destination_not_hard_zone():
    from api.domain.preferences import PreferenceState, apply_preference_patch
    from api.services.rental_extraction import (
        RentalPatchModelOutput,
        recover_model_preferences,
    )

    message = "NUS附近"
    state = PreferenceState()
    output = RentalPatchModelOutput.model_validate(
        {
            "reply": "已记下",
            "ready": False,
            "profile": None,
            "patch": {
                "base_revision": 0,
                "operations": [
                    {
                        "op": "set",
                        "field": "location.area",
                        "value": message,
                        "strength": "hard",
                        "source_message_id": "m",
                        "evidence_text": message,
                    }
                ],
            },
        }
    )
    recovered, _ = recover_model_preferences(
        output, state=state, message=message, client_message_id="m"
    )
    updated = apply_preference_patch(
        state,
        recovered.patch,
        user_message=message,
        client_message_id="m",
        proposed_profile=None,
    ).state
    assert F.LOCATION_AREA not in {v.field for v in updated.values}
    request = search_request_for_preferences(updated)
    assert request.destination_anchors == ("NUS",) and not request.locations


def test_genuine_ambiguity_dominates_even_a_large_candidate_split():
    from api.domain.preferences import PreferenceClarification

    state = parse("NUS租房间")
    state.pending_clarifications = (
        PreferenceClarification(
            field=F.LOCATION_AREA,
            source_message_id="m",
            evidence_text="地点不确定",
            reason="存在歧义",
        ),
    )
    result = shaped(
        prices=tuple([1000] * 25 + [3500] * 25),
        privacy=tuple(["private_room"] * 50),
        bathroom=tuple([None] * 50),
    )
    plan = question_plan(state, "地点不确定", result)
    assert plan.questions[0].field == F.LOCATION_AREA
    assert plan.reason_codes == ("AMBIGUITY_FIRST",)


def test_complete_unknown_only_discloses_separate_provisional_cards_not_verified_matches():
    state = complete()
    decision = choose_decision(
        state, "谢谢", inventory("pending", "pending", "pending", "pending")
    )
    assert decision.action == "no_suitable_candidates"
    assert len(decision.candidate_ids) == 3
    assert not decision.questions
    assert "不代表硬条件已满足" in decision.summary
