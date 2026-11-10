from decimal import Decimal

import pytest
from test_candidate_authority_spec095 import context, room

from api.domain.preferences import PreferenceValue
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import assess_candidate, assessment_input
from api.domain.rental_offer_object import offered_object


@pytest.mark.parametrize('title,description,kind', [
    ('Kim Keat Ave 咖啡店多个餐饮摊位出租', '194 Kim Keat Ave 餐饮业务，1500/月。', 'commercial'),
    ('🏠 直落布兰雅女四人间床位出租', '女四人间现有上铺出租，4房式整套住8人，500/月。', 'bedspace'),
])
def test_bad_whole_unit_normalization_cannot_admit_wrong_object_or_party_price(title, description, kind):
    facts = inspect_candidate(title=title, description=description, listing_type='whole_unit', metadata={})
    row = room(description=description, price=Decimal(500)).model_copy(update={
        'title': title, 'listing_type': 'whole_unit', 'advisor_evidence': facts})
    ctx = context(3)
    ctx = ctx.model_copy(update={'state': ctx.state.model_copy(update={'values': (*ctx.state.values,
        PreferenceValue(field='rental_mode', value='whole_unit', strength='hard',
            source_message_id='s', evidence_text='要整租'))})})
    decision = assess_candidate(assessment_input(row), ctx)
    assert facts.offer_object.kind == kind
    assert decision.eligibility == 'excluded'
    assert decision.automatic_route == 'excluded_known_conflict'
    assert decision.candidate_evaluation.group == 'excluded'
    assert decision.qualified_monthly_price is None


@pytest.mark.parametrize('title,description', [
    ('整套出租', '楼下咖啡店摊位出租，附近有餐饮。'),
    ('整套出租', '房间内有上下铺，但没有床位出租。'),
    ('整套出租', '附近 office space for rent。'),
])
def test_nearby_business_and_negated_offer_not_misclassified(title, description):
    assert offered_object(title, description).kind == 'unknown'


def test_private_projection_roundtrip_retains_object_and_exclusion():
    from api.domain.rental_candidate_evidence import CandidateEvidence
    from api.services.evidence_projection import parse
    payload = parse({'title': '咖啡店餐饮摊位出租', 'description': '月租1500',
        'listing_type': 'whole_unit', 'metadata': {}, 'lease_term': None,
        'address': None, 'observed_at': '2026-11-10T00:00:00+00:00'}, include_origin=False)
    cold = CandidateEvidence.model_validate(payload['facts'])
    assert cold.offer_object.kind == 'commercial'
    row = room(description='月租1500', price=Decimal(1500)).model_copy(update={
        'title': '咖啡店餐饮摊位出租', 'listing_type': 'whole_unit', 'advisor_evidence': cold})
    decision = assess_candidate(assessment_input(row), context(3))
    assert decision.eligibility == 'excluded' and decision.qualified_monthly_price is None
