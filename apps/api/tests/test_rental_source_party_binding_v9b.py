"""Frozen amount/party source relations, not new household-count support."""
import json
from pathlib import Path

import pytest
from test_rental_price_evidence import household, room
from test_source_purpose_claim_boundary_v8 import advert

from api.domain.advertised_offers import advertised_offers
from api.domain.rental_decision import decision_evidence
from api.domain.rental_price_evidence import (
    compatible_monthly_price_proofs,
    source_monthly_price_proofs,
)

GOLD = json.loads((Path(__file__).parent / 'fixtures/price_party_material_v9b_gold.json').read_text())['cases']


@pytest.mark.parametrize('case', GOLD, ids=lambda case: case['id'])
def test_independent_frozen_source_amount_party_relations(case):
    row = advert(case['raw_description'])
    before = row.model_dump_json()
    proofs = source_monthly_price_proofs(row)
    compatible = compatible_monthly_price_proofs(row, occupants=case['query_occupants'])
    amounts = {int(proof.amount) for proof in compatible}
    assert not amounts.intersection(case['expected']['forbidden_singleton_amounts'])
    assert set(case['expected']['required_singleton_amounts']) <= amounts
    other = case['expected']['retain_otherparty_source_amount']
    if other is not None:
        assert any(int(proof.amount) == other and proof.occupants == 2 for proof in proofs)
    assert all(proof.occupants in {None, 1, 2} for proof in proofs)
    for proof in proofs:
        for span in proof.source_spans:
            assert getattr(row, span.field)[span.start:span.end] == span.quote
    assert row.model_dump_json() == before


@pytest.mark.parametrize('raw', ['三个人住1800一个月，单人价格请询问。', '3人住1800一个月，单人价格请询问。'])
def test_derived_offers_and_current_decision_never_turn_other_party_price_into_singleton(raw):
    row = room(description=raw, price=1800)
    assert not any(offer.monthly_total == 1800 and offer.occupants == 1 for offer in advertised_offers(row.title + '\n' + raw))
    assert not any(offer.monthly_total == 1800 and offer.occupants == 1 for offer in row.advisor_evidence.advertised_offers)
    decision = decision_evidence(row, household())
    assert decision.comparable_monthly_total is None and decision.price_status != 'comparable'
    assert not any(offer.monthly_total == 1800 and offer.occupants == 1 for offer in decision.offers)


@pytest.mark.parametrize('raw', ['普通房1300/月。', 'Common room $1300/month.', '普通房1300/月，Living with 1:1 Female Landlord - NO Couple Room'])
def test_ordinary_unqualified_monthly_advertisement_still_has_singleton_evidence(raw):
    row = room(description=raw, price=1300)
    assert compatible_monthly_price_proofs(row, occupants=1, amount=1300)


@pytest.mark.parametrize('case', GOLD, ids=lambda case: case['id'])
def test_actual_candidate_parser_retains_no_forbidden_singleton_offer(case):
    from api.domain.rental_candidate_evidence import inspect_candidate
    facts = inspect_candidate(title='普通房', description=case['raw_description'], listing_type='room', metadata={})
    assert not any(offer.occupants == 1 and int(offer.monthly_total) in case['expected']['forbidden_singleton_amounts']
        for offer in facts.advertised_offers if offer.monthly_total is not None)


@pytest.mark.parametrize('raw', ['31人住1800一个月，单人价格请询问。', '十三个人住1800一个月，单人价格请询问。',
    '3 people $1800/month, single occupancy price on enquiry.'])
def test_unsupported_explicit_count_never_matches_a_single_digit_suffix_or_inquiry(raw):
    row = advert(raw)
    assert not compatible_monthly_price_proofs(row, occupants=1, amount=1800)
    assert not any(offer.occupants == 1 and offer.monthly_total == 1800 for offer in advertised_offers(raw))
