"""Raw advertised price evidence survives an unqualified display projection."""
from copy import deepcopy
from decimal import Decimal

import pytest
from test_candidate_authority_spec095 import context, room

from api.domain.normalization import FieldStatus
from api.domain.rental_decision import (
    AdvertisedPriceField,
    NormalizedSourcePrice,
    assess_candidate,
    assessment_input,
)
from api.domain.search import (
    ListingSearchResult,
    SearchListing,
    SearchScreening,
    restore_server_search_result,
)
from api.services.rental_task_lifecycle import json_value


def projected_source(*, description='单人1400/月。', source_status='PRESENT', pair=False):
    row = room(description=description, price=Decimal('1400.00'))
    fields = [AdvertisedPriceField(field='monthly_rent_sgd', amount=Decimal('1400.00'),
        status=source_status, reference=f'observation:{row.observation_id}:monthly_rent_sgd')]
    if pair:
        fields.append(AdvertisedPriceField(field='two_occupant_rent_sgd', amount=Decimal('1700.00'),
            status='PRESENT', reference=f'observation:{row.observation_id}:two_occupant_rent_sgd'))
    statuses = {**row.field_statuses, **{field.field: FieldStatus(field.status) for field in fields}}
    row = row.model_copy(update={'advertised_price_fields': tuple(fields), 'field_statuses': statuses,
        **({'two_occupant_rent_sgd': Decimal('1700.00')} if pair else {})})
    raw = assessment_input(row)
    decision = assess_candidate(raw, context().model_copy(update={'scope': 'source_browse'}))
    # Display fit is deliberately unknown. It must not overwrite the source's
    # independently retained amount/status in the assessment-input adapter.
    projected = row.model_copy(update={'monthly_rent_sgd': None,
        'two_occupant_rent_sgd': None if pair else row.two_occupant_rent_sgd,
        'field_statuses': {**statuses, **{field.field: FieldStatus.AMBIGUOUS for field in fields}},
        'screening': SearchScreening(**decision.screening_result.model_dump()),
        'candidate_assessment': decision})
    return raw, decision, ListingSearchResult(rule_set_version='m05-search-v1', total=1, listings=(projected,))


@pytest.mark.parametrize('pair', [False, True])
def test_unknown_display_price_does_not_destroy_original_source_identity(pair):
    raw, decision, result = projected_source(pair=pair)
    assert decision.qualified_monthly_price is None
    restored = restore_server_search_result(json_value(result), owner_id='owner', task_id='task')
    row = restored.listings[0]
    assert row.monthly_rent_sgd is None  # no promotion of source amount to comparable price
    assert assessment_input(row).source_identity == raw.source_identity == decision.source_identity
    assert row.candidate_assessment.qualified_monthly_price is None


def test_original_source_ambiguity_is_not_replaced_by_present_display_status():
    raw, decision, result = projected_source(source_status='AMBIGUOUS')
    row = result.listings[0].model_copy(update={'monthly_rent_sgd': Decimal(1400),
        'field_statuses': {**result.listings[0].field_statuses, 'monthly_rent_sgd': FieldStatus.PRESENT}})
    assert raw.monthly_rent_sgd is None
    assert assessment_input(row).monthly_rent_sgd is None
    assert assessment_input(row).source_identity == decision.source_identity


@pytest.mark.parametrize('fault', ['amount', 'status', 'description', 'owner', 'task'])
def test_raw_price_adapter_keeps_tamper_and_context_rejection(fault):
    _, _, result = projected_source()
    payload = deepcopy(json_value(result))
    owner, task = 'owner', 'task'
    if fault == 'amount':
        payload['listings'][0]['advertised_price_fields'][0]['amount'] = '1'
    elif fault == 'status':
        payload['listings'][0]['advertised_price_fields'][0]['status'] = 'AMBIGUOUS'
    elif fault == 'description':
        payload['listings'][0]['description'] = '不同广告，价格另询。'
    elif fault == 'owner':
        owner = 'foreign'
    else:
        task = 'foreign'
    with pytest.raises(ValueError, match='SERVER_SEARCH_EVIDENCE_'):
        restore_server_search_result(payload, owner_id=owner, task_id=task)


def test_missing_normalized_price_retains_source_offer_across_pair_display_projection():
    row = room(description='普通房 $1250/月。', price=None)
    row = row.model_copy(update={'field_statuses': {**row.field_statuses,
        'monthly_rent_sgd': FieldStatus.MISSING, 'two_occupant_rent_sgd': FieldStatus.MISSING}})
    raw = assessment_input(row)
    decision = assess_candidate(raw, context(2))
    assert raw.monthly_rent_sgd == Decimal(1250)
    assert decision.qualified_monthly_price is None
    inputs = tuple(NormalizedSourcePrice(field=field, amount=None, status='MISSING',
        reference=f'observation:{row.observation_id}:{field}')
        for field in ('monthly_rent_sgd', 'two_occupant_rent_sgd'))
    projected = row.model_copy(update={'monthly_rent_sgd': None,
        'field_statuses': {**row.field_statuses, 'monthly_rent_sgd': FieldStatus.AMBIGUOUS},
        'normalized_source_prices': inputs, 'candidate_assessment': decision})
    result = ListingSearchResult(rule_set_version='m05-search-v1', total=1, listings=(projected,))
    restored = restore_server_search_result(json_value(result), owner_id='owner', task_id='task')
    assert assessment_input(restored.listings[0]).source_identity == decision.source_identity
    assert restored.listings[0].monthly_rent_sgd is None
    assert restored.listings[0].candidate_assessment.qualified_monthly_price is None
    assert 'normalized_source_prices' not in projected.model_dump(mode='json')
    with pytest.raises(ValueError, match='SERVER_DERIVED_SEARCH_EVIDENCE_NOT_PUBLIC_INPUT'):
        SearchListing.model_validate(json_value(projected))
    for changed in (inputs[:1], (inputs[0].model_copy(update={'reference': 'foreign'}), inputs[1])):
        with pytest.raises(ValueError, match='SOURCE_PRICE_INPUT_NOT_BOUND'):
            assessment_input(projected.model_copy(update={'normalized_source_prices': changed}))
