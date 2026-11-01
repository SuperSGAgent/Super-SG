"""Authored presentation grouping is independent of suitability or raw excerpts."""
from api.domain.rental_constraint_presentation import constraint_presentations
from api.domain.rental_decision import (
    RentalCondition,
    RentalDecision,
    RentalOfferEvidence,
)


def condition(topic, quote, *, required=None, outcome='conflict', field='description', start=0, oid='obs'):
    return RentalCondition(topic=topic, quote=quote, required_value=required,
        outcome=outcome, field=field, span=(start, start + len(quote)),
        reference=f'observation:{oid}:{field}')


def decision(*conditions, offers=()):
    return RentalDecision(listing_id='listing', observation_id='obs',
        automatic_route='excluded_known_conflict', price_status='party_or_period_unknown',
        eligibility='excluded', conditions=conditions, offers=offers)


def test_repeated_bilingual_cooking_is_one_group_with_all_proof_unchanged():
    source = decision(condition('cooking', '不可以煮'), condition('cooking', 'No cooking', start=50),
        condition('cooking', '不可以煮', required='false'))
    before = source.model_dump()
    groups = constraint_presentations(source)
    assert len(groups) == 1 and len(groups[0].conditions) == 3
    assert groups[0].quote(chinese=True) == '不可以煮'
    assert groups[0].quote(chinese=False) == 'No cooking'
    assert source.model_dump() == before and source.eligibility == 'excluded'


def test_gender_generic_exact_proof_alias_does_not_duplicate_specific_predicate():
    groups = constraint_presentations(decision(condition('roommate_occupant', '限女生'),
        condition('occupant_gender', '限女生', required='female'),
        condition('occupant_gender', 'Female only', required='female', start=50)))
    assert len(groups) == 1 and groups[0].topic == 'occupant_gender'
    assert len(groups[0].conditions) == 3


def test_distinct_restrictions_and_qualification_predicates_remain_separate():
    groups = constraint_presentations(decision(condition('occupant_gender', '限女生', required='female'),
        condition('cooking', '不可以煮', required='false'),
        condition('landlord_resident', '屋主同住', required='true'),
        condition('tenant_qualification', '仅学生', required='student'),
        condition('tenant_qualification', '仅华人', required='chinese')))
    assert len(groups) == 5
    assert {group.conditions[0].required_value for group in groups} >= {'student', 'chinese'}


def test_direct_same_policy_conflict_subsumes_generic_missing_field_without_erasing_proof():
    groups = constraint_presentations(decision(condition('cooking', '禁止煮饭', required='false'),
        condition('required_source_evidence', '', outcome='needs_source', field='cooking_allowed')))
    assert [(group.topic, group.outcome) for group in groups] == [
        ('cooking', 'conflict')]
    assert len(groups[0].conditions) == 2


def test_observation_and_unresolved_predicates_are_not_merged():
    groups = constraint_presentations(decision(condition('cooking', 'No cooking', oid='one'),
        condition('cooking', 'No cooking', oid='two'),
        condition('unclassified_condition', '仅限轮班工作人员'),
        condition('unclassified_condition', '仅限长期租客')))
    assert len(groups) == 4


def test_offer_variants_remain_separate_and_unbound_offer_evidence_is_not_merged():
    offers = tuple(RentalOfferEvidence(offer_id=str(index), occupants=1,
        monthly_total=1200, quote='room', source_spans=((left, left + 40),),
        period_basis='explicit_month', accommodation_scope='single_room_advertisement')
        for index, left in enumerate((0, 100)))
    groups = constraint_presentations(decision(condition('cooking', 'No cooking', start=1),
        condition('cooking', 'No cooking', start=101),
        condition('cooking', 'No cooking', start=200),
        condition('cooking', 'No cooking', start=300), offers=offers))
    assert len(groups) == 4


def test_opposing_gender_and_unclassified_mixed_predicates_stay_visible():
    groups = constraint_presentations(decision(condition('occupant_gender', '限女生', required='female'),
        condition('occupant_gender', '限男生', required='male'),
        condition('roommate_occupant', '仅限女生和持工作准证')))
    assert len(groups) == 3


def test_direct_conflict_does_not_erase_another_offer_policy_unknown():
    offers = tuple(RentalOfferEvidence(offer_id=str(index), occupants=1, monthly_total=1200,
        quote='room', source_spans=((left, left + 40),), period_basis='explicit_month',
        accommodation_scope='single_room_advertisement') for index, left in enumerate((0, 100)))
    source = decision(condition('cooking', 'No cooking', start=1),
        condition('cooking', '', outcome='needs_source', start=105), offers=offers)
    before = source.model_dump()
    groups = constraint_presentations(source)
    assert [(group.topic, group.outcome) for group in groups] == [('cooking', 'conflict'), ('cooking', 'needs_source')]
    assert source.model_dump() == before


def test_quoted_uncertainty_without_same_applicable_direct_proof_remains_visible():
    groups = constraint_presentations(decision(condition('cooking', 'No cooking', oid='other'),
        condition('required_source_evidence', '', outcome='needs_source', field='cooking_allowed')))
    assert len(groups) == 2
