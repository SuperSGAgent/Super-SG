"""SPEC095: one candidate assessment, not normalized-price qualification."""
from decimal import Decimal

import pytest
from test_recommendation_eligibility_projection import listing as typed_listing
from test_rental_price_evidence import household
from test_rental_price_evidence import room as raw_room

from api.domain.rental_decision import (
    ASSESSMENT_POLICY_VERSION,
    CandidateAssessmentContext,
    assess_candidate,
    assessment_input,
    decision_evidence,
    source_snapshot,
)
from api.domain.screening import (
    ScreeningCriterion,
    ScreenListingRequest,
    evaluate_listing_screening,
)
from api.domain.search import SearchListing, SearchScreening
from api.services.recommendations import RecommendationService

CASES = (
    ('三个人住1800一个月，单人价格请询问。', 1800, 1, False),
    ('3人住1800一个月，单人价格请询问。', 1800, 1, False),
    ('两个人住1200一个月。', 1200, 1, False),
    ('一个人住900一个月。', 900, 1, True),
    ('两个人住1200一个月。', 1200, 2, True),
    ('普通房1300/月。', 1300, 1, True),
)


def room(*,description,price):
    raw=raw_room(description=description,price=price)
    return typed_listing(description=description).model_copy(update={
        'listing_id':raw.listing_id,'observation_id':raw.observation_id,
        'title':raw.title,'monthly_rent_sgd':price,'advisor_evidence':raw.advisor_evidence,
    })

def criterion():
    return ScreeningCriterion(criterion_id='preference:budget.max_monthly_sgd',kind='HARD',type='maximum_monthly_rent_sgd',target=2200)

def context(party=1):
    return CandidateAssessmentContext(state=household(party),criteria=(criterion(),),catalog_revision='catalog-test',owner_id='owner',task_id='task')

def with_screening(row, screening, assessment=None):
    return row.model_copy(update={'screening':SearchScreening(**screening.model_dump()),'candidate_assessment':assessment})

@pytest.mark.parametrize('raw,amount,party,qualified',CASES)
def test_one_producer_controls_screening_and_actual_cards(raw,amount,party,qualified):
    row=room(description=raw,price=Decimal(amount));ctx=context(party)
    decision=assess_candidate(assessment_input(row),ctx)
    assert decision.assessment_policy_version==ASSESSMENT_POLICY_VERSION
    assert (decision.qualified_monthly_price is not None) is qualified
    screened=decision.screening_result
    assert screened.comparison_scope=='current_party'
    assert screened.decisions[0].status.value==('HARD_PASS' if qualified else 'UNKNOWN')
    assert screened.decisions[0].evidence.authority=='current_party'
    row=with_screening(row,screened,decision)
    for supplied in (decision,None):
        card=RecommendationService._candidate(row,None,decision=supplied)
        positive=[x for x in card.satisfied if '预算' in x and ('范围内' in x or '相符' in x)]
        assert bool(positive) is qualified
    # Derived object is private; scope and evidence authority survive real JSON.
    payload=row.model_dump(mode='json');assert 'candidate_assessment' not in payload
    restored=SearchListing.model_validate(payload)
    assert restored.candidate_assessment is None
    assert restored.screening.comparison_scope=='current_party'
    assert restored.screening.decisions[0].evidence.authority=='current_party'
    assert 'assessment_context' not in decision.model_dump(mode='json')
    assert 'candidate_evaluation' not in decision.model_dump(mode='json')
    budget=next(r for r in decision.candidate_evaluation.criteria if r.criterion.value=='budget.max_monthly_sgd')
    assert budget.result==('pass' if qualified else 'unknown')


def test_raw_browse_math_is_explicit_source_filter_not_personal_fit():
    row=room(description=CASES[0][0],price=Decimal(1800))
    result=evaluate_listing_screening(ScreenListingRequest(listing_id=row.listing_id,observation_id=row.observation_id,criteria=(criterion(),)),source_snapshot(assessment_input(row)))
    assert result.decisions[0].status.value=='HARD_PASS' and result.comparison_scope=='source_filter'
    decision=decision_evidence(row,household())
    assert decision.qualified_monthly_price is None
    for supplied in (None,decision):
        card=RecommendationService._candidate(with_screening(row,result),None,decision=supplied)
        assert not any('预算' in x and ('相符' in x or '范围内' in x) for x in card.satisfied)


def test_source_browse_context_never_invents_current_party():
    row=room(description='一个人住900一个月。',price=Decimal(900))
    decision=assess_candidate(assessment_input(row),context().model_copy(update={'scope':'source_browse'}))
    assert decision.qualified_monthly_price is None
    assert decision.screening_result.comparison_scope=='source_filter'
    assert decision.screening_result.decisions[0].status.value=='HARD_PASS'
    assert not any('预算' in s and '相符' in s for s in RecommendationService._candidate(row,None,decision=decision).satisfied)


def test_legacy_screening_missing_scope_is_not_current():
    row=room(description='一个人住900一个月。',price=Decimal(900))
    data=row.screening.model_dump();data.pop('comparison_scope',None)
    restored=SearchScreening.model_validate(data)
    assert restored.comparison_scope=='legacy_unqualified'


def test_supplied_assessment_is_bound_to_source_party_owner_task_catalog():
    row=room(description='一个人住900一个月。',price=Decimal(900))
    ctx=context();decision=assess_candidate(assessment_input(row),ctx)
    kwargs={'owner_id':'owner','task_id':'task','catalog_revision':'catalog-test'}
    bound={str(row.listing_id):decision}
    assert RecommendationService._decisions((row,),ctx.state,bound,**kwargs)[str(row.listing_id)] is decision
    for change in ({'owner_id':'foreign'},{'task_id':'foreign'},{'catalog_revision':'foreign'}):
        with pytest.raises(ValueError,match='CONTEXT_MISMATCH'):
            RecommendationService._decisions((row,),ctx.state,bound,**(kwargs|change))
    for stale_row,stale_state,stale in (
        (row,household(2),decision),
        (row.model_copy(update={'description':'单人价格请询问。'}),ctx.state,decision),
        (row,ctx.state,decision.model_copy(update={'assessment_policy_version':None})),
    ):
        with pytest.raises(ValueError,match='ASSESSMENT_STALE'):
            RecommendationService._decisions((stale_row,),stale_state,{str(row.listing_id):stale},**kwargs)


def test_incomplete_present_price_never_becomes_qualified_or_crashes():
    row=room(description='一个人住900一个月。',price=None)
    row=row.model_copy(update={'field_statuses':{'monthly_rent_sgd':'PRESENT'}})
    decision=assess_candidate(assessment_input(row),context())
    assert decision.qualified_monthly_price is None
    assert decision.screening_result.decisions[0].status.value=='UNKNOWN'
