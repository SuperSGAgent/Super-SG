"""Permission to consider a candidate is not satisfaction of a preference."""
from decimal import Decimal

import pytest
from test_candidate_authority_spec095 import room

from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_claim_projection import project_rental_claims
from api.domain.rental_decision import (
    CandidateAssessmentContext,
    assess_candidate,
    assessment_input,
)
from api.services.rental_search import search_request_for_preferences


@pytest.mark.parametrize("hard", [False, True])
@pytest.mark.parametrize("missing_normalization", [False, True])
@pytest.mark.parametrize("matches", [False, True])
def test_source_cooking_predicate_not_permissive_clearance_controls_fit(hard, missing_normalization, matches):
    source = "可以正常做饭。" if matches else "不可以煮饭。"
    row = room(description="普通房1300/月。" + source, price=Decimal(1300))
    row = row.model_copy(update={"cooking_allowed": None if missing_normalization else matches,
        "field_statuses": {"cooking_allowed": "MISSING" if missing_normalization else "PRESENT"}})
    state = PreferenceState(values=(PreferenceValue(field="cooking.required", value=True,
        strength="hard" if hard else "soft", source_message_id="u", evidence_text="需要正常做饭"),))
    request = search_request_for_preferences(state, infer_legacy_evidence=False)
    decision = assess_candidate(assessment_input(row), CandidateAssessmentContext(state=state, criteria=request.criteria))
    criterion = decision.screening_result.decisions[0]
    expected = ("HARD_PASS" if hard else "SOFT_MATCH") if matches else ("HARD_FAIL" if hard else "SOFT_MISS")
    assert criterion.status.value == expected
    assert decision.candidate_evaluation.criteria[0].result == ("pass" if matches else "fail")
    assert (decision.eligibility == "excluded") is (hard and not matches)
    projection = project_rental_claims(row, decision)
    assert bool([term for term in projection.validated_pass_terms if term.topic == "cooking"]) is matches


@pytest.mark.parametrize("missing_normalization", [False, True])
def test_same_contract_preserves_soft_landlord_mismatch_without_exclusion(missing_normalization):
    row = room(description="普通房1300/月。与屋主同住。", price=Decimal(1300))
    row = row.model_copy(update={"landlord_resident": None if missing_normalization else True,
        "field_statuses": {"landlord_resident": "MISSING" if missing_normalization else "PRESENT"}})
    state = PreferenceState(values=(PreferenceValue(field="landlord_resident.accepted", value=False,
        strength="soft", source_message_id="u", evidence_text="最好不与屋主同住"),))
    request = search_request_for_preferences(state, infer_legacy_evidence=False)
    decision = assess_candidate(assessment_input(row), CandidateAssessmentContext(state=state, criteria=request.criteria))
    assert decision.screening_result.decisions[0].status.value == "SOFT_MISS"
    assert decision.candidate_evaluation.criteria[0].result == "fail"
    assert decision.eligibility != "excluded"
    assert not any(term.topic == "landlord_resident" for term in project_rental_claims(row, decision).validated_pass_terms)
