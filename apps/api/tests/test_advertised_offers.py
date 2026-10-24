from decimal import Decimal
from uuid import uuid4

import pytest

from api.domain.advertised_offers import advertised_offers, unique_offer_price
from api.domain.normalization import FieldStatus
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.screening import ListingSnapshot, ScreeningEvidence
from api.services.rental_candidate_evidence import advertised_snapshot


@pytest.mark.parametrize("text,people,amount", [
    ("两个人住1200一个月", 2, 1200),
    ("couple SGD 1,200 per month", 2, 1200),
    ("单人每月900", 1, 900),
    ("ordinary room $950/month", None, 950),
])
def test_monthly_household_offer_is_bound_to_an_exact_source_clause(text, people, amount):
    offers = advertised_offers(text)
    assert unique_offer_price(offers, people) == Decimal(amount)
    assert offers[0].text == text


@pytest.mark.parametrize("text", [
    "两人每人600一个月", "2 pax $600 per person per month",
    "两人1200至1500一个月", "两人每天120日租", "两人1200",
    "单人900两人1200一个月", "不是两人1200一个月",
])
def test_incomparable_or_unlinked_prices_never_become_household_totals(text):
    assert unique_offer_price(advertised_offers(text), 2) is None


def test_source_limit_and_ambiguous_multiple_premises():
    offers = advertised_offers("普通房招一位男生")
    assert offers[0].occupant_limit == 1
    assert advertised_offers("两个人1200一个月", multiple_addresses=True) == ()


def snapshot(**values):
    fields = {"monthly_rent_sgd", "two_occupant_rent_sgd", "max_occupants", "two_occupants_allowed"}
    return ListingSnapshot(listing_id=uuid4(), observation_id=uuid4(), evidence={
        field: ScreeningEvidence(field=field, normalized_value=values.get(field),
            field_status="PRESENT" if field in values else "MISSING",
            normalization_provenance_reference="original") for field in fields})


def test_read_time_offer_supplements_missing_fields_not_original_observations():
    original = snapshot()
    facts = inspect_candidate(title="主人房", description="两个人住1200一个月",
                              listing_type="room", metadata={})
    after = advertised_snapshot(original, facts, "room")
    assert after.evidence["two_occupant_rent_sgd"].normalized_value == Decimal(1200)
    assert after.evidence["two_occupants_allowed"].normalized_value is True
    assert "两个人住1200一个月" in after.evidence["two_occupant_rent_sgd"].normalization_provenance_reference
    assert original.evidence["two_occupant_rent_sgd"].field_status == FieldStatus.MISSING
    assert "advertised_offers" not in facts.model_dump()
    conflict = advertised_snapshot(snapshot(two_occupant_rent_sgd=Decimal(1400)), facts, "room")
    assert conflict.evidence["two_occupant_rent_sgd"].field_status == FieldStatus.AMBIGUOUS
    assert conflict.evidence["two_occupant_rent_sgd"].normalized_value is None


def test_single_person_limit_blocks_couple_before_route_work():
    facts = inspect_candidate(title="普通房", description="招一位男生，每月900",
                              listing_type="room", metadata={})
    after = advertised_snapshot(snapshot(), facts, "room")
    assert after.evidence["max_occupants"].normalized_value == 1
    assert after.evidence["two_occupants_allowed"].normalized_value is False


def test_other_residents_and_extra_fees_are_not_the_offered_party_price():
    assert unique_offer_price(advertised_offers("水电每月100"), None) is None
    assert unique_offer_price(advertised_offers("utilities $100 per month"), None) is None
    offers = advertised_offers("two people already live in the flat, common room $900/month")
    assert unique_offer_price(offers, 2) is None
    assert unique_offer_price(offers, None) == Decimal(900)
    assert unique_offer_price(advertised_offers("主人房，两个人住1200一个月"), 2) == Decimal(1200)


def test_conflicting_projection_and_offer_prices_do_not_reappear_as_display_prices():
    from types import SimpleNamespace

    from api.domain.search import ListingSearchRequest
    from api.services.rental_candidate_evidence import verified_advisor_monthly_price
    facts = inspect_candidate(title="普通房", description="月租1400；单人900每月", listing_type="room", metadata={})
    doc = SimpleNamespace(listing_type="room", monthly_rent_sgd=None, field_statuses={})
    assert advertised_snapshot(snapshot(), facts, "room").evidence["monthly_rent_sgd"].field_status == FieldStatus.AMBIGUOUS
    assert verified_advisor_monthly_price(doc, ListingSearchRequest(), facts) is None
