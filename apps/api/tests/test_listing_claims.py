from datetime import date

import pytest
from test_progressive_recommendations import _listing

from api.domain.listing_claims import assess_listing_claims
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.domain.screening import CriterionDecision
from api.domain.search import CandidateEligibility
from api.services.conversation_tools import ConversationTools
from api.services.recommendations import RecommendationService


def listing(*, field="availability_date", value=date(2026, 9, 13), status="HARD_PASS", monthly="verified"):
    row = _listing(eligibility=CandidateEligibility.ELIGIBLE, rent=900)
    decision = CriterionDecision(
        criterion_id="preference:check", kind="HARD", type="latest_acceptable_availability_date",
        operator="LESS_THAN_OR_EQUAL", target="2026-11-20", status=status,
        rule_id="test", rule_set_version="m05-search-v1", listing_id=row.listing_id,
        observation_id=row.observation_id,
        evidence={"field":field,"normalized_value":value,"field_status":"PRESENT" if value is not None else "MISSING",
                  "normalization_provenance_reference":"observation:"+str(row.observation_id)},
        reason_code="CRITERION_SATISFIED" if status=="HARD_PASS" else "MISSING_VALID_EVIDENCE",
        explanation="source comparison only",
    )
    return row.model_copy(update={
        "advisor_evidence":CandidateEvidence(monthly_status=monthly),
        "screening":row.screening.model_copy(update={"decisions":(decision,)}),
    })


def test_past_advertised_availability_is_never_a_current_confirmation():
    row=listing();before=row.model_dump_json()
    assessment=assess_listing_claims(row)
    assert not any("入住日期" in s for s in assessment.comparisons)
    assert any("2026-09-13" in s and "不是当前空房" in s for s in assessment.unknowns)
    assert assessment.live_availability=="not_checked"
    assert row.model_dump_json()==before
    assert row.screening.decisions[0].status.value=="HARD_PASS"


def test_missing_availability_does_not_gain_evidence_from_active_publication():
    assessment=assess_listing_claims(listing(value=None,status="UNKNOWN"))
    assert assessment.live_availability=="not_checked"
    assert any("入住日期尚无" in s for s in assessment.unknowns)


def test_reading_detail_does_not_upgrade_authority_or_live_availability():
    row=listing()
    for detail in (False,True):
        card=ConversationTools.card(row,detail=detail)
        assert card["claim_assessment"]==assess_listing_claims(row).model_dump(mode="json")
        assert card["claim_assessment"]["live_availability"]=="not_checked"


def test_model_observation_and_recommendation_share_the_same_unknowns():
    row=listing();assessment=assess_listing_claims(row)
    candidate=RecommendationService._candidate(row,None)
    assert all(s in candidate.unknowns for s in assessment.unknowns)
    assert not any("入住日期符合要求" in s for s in candidate.satisfied)
    # A verified period alone has no current-party budget authority.
    assert any("900" in text and "适用性" in text for text in candidate.unknowns)
    assert not any("预算" in text for text in candidate.satisfied)


def test_boolean_cooking_flag_does_not_confirm_normal_dinner_policy():
    row=listing(field="cooking_allowed",value=True)
    assessment=assess_listing_claims(row)
    assert not any("做饭" in s for s in assessment.comparisons)
    assert any("具体方式、频率和时段" in s for s in assessment.unknowns)


def test_ambiguous_price_period_does_not_become_verified_monthly_rent():
    assessment=assess_listing_claims(listing(monthly="unknown"))
    assert not any("广告月租" in s for s in assessment.comparisons)
    assert any("月租计价依据仍待核实" in s for s in assessment.unknowns)


@pytest.mark.parametrize('status', ['UNKNOWN', 'UNSUPPORTED'])
def test_unknown_full_commute_does_not_claim_no_reference_measurements(status):
    row = listing(field='commute.max_minutes', value=None, status=status)
    before = row.model_dump_json()
    claims = assess_listing_claims(row)
    assert '房源到目的地的完整通勤仍待核实。' in claims.unknowns
    assert not any('通勤尚无' in text for text in claims.unknowns)
    assert row.model_dump_json() == before
    assert claims.live_availability == 'not_checked'
    assert all(text in RecommendationService._candidate(row, None).unknowns for text in claims.unknowns)


def test_measured_scenario_comparison_is_preserved_without_promoting_doorstep_claim():
    from test_candidate_authority_repair_spec095 import route_fixture

    from api.commute.advisor_evaluation import apply_route_evidence
    accepted, original_row, result, route = route_fixture(hard=False)
    route.total_seconds = 17 * 60
    row = apply_route_evidence(accepted, result, {original_row.listing_id: route}, estimated=True).listings[0]
    before = row.model_dump_json()
    claims = assess_listing_claims(row)
    assert '参考通勤估算在期望范围内（非实时保证）' in claims.comparisons
    assert not any('完整通勤' in text for text in claims.comparisons)
    assert row.model_dump_json() == before


def test_source_route_rule_string_alone_is_not_current_measurement_authority():
    row = listing(field='commute.max_minutes', value=17, status='SOFT_MATCH')
    original = row.screening.decisions[0]
    forged = original.model_copy(update={'rule_id':'advisor.route-estimate.v1'})
    row = row.model_copy(update={'screening':row.screening.model_copy(update={'decisions':(forged,)})})
    assert '参考通勤估算在期望范围内（非实时保证）' not in assess_listing_claims(row).comparisons
