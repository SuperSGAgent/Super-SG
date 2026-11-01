"""Frozen independent source-purpose/material contracts, no external work."""
import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_rental_decision_pipeline import cooking_state
from test_rental_owned_comparison import factual_tools
from test_rental_source_quotation_v9b import quoted_tools
from test_source_purpose_claim_boundary_v8 import advert

from api.domain.rental_decision import decision_evidence
from api.domain.rental_room_facets import room_comparison_facets
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_advice_delivery import source_advice_projection
from api.services.rental_owned_comparison import owned_source_comparison
from api.services.rental_requested_source_facets import requested_source_facets
from api.services.rental_source_facet_delivery import (
    issue_source_facet_delivery,
    source_facet_delivery_complete,
    validate_source_facet_delivery,
)
from api.services.rental_source_quotation import issue_source_quotations, occurrence

GOLD = json.loads((Path(__file__).parent / 'fixtures/source_facet_material_v9b_gold.json').read_text())['cases']


@pytest.mark.parametrize('case', GOLD, ids=lambda case: case['id'])
def test_independent_current_user_presentation_purpose(case):
    purposes = requested_source_facets(case['user_message'])
    assert ('air_conditioning' in {purpose.feature for purpose in purposes}) is case['expected']['explicit_user_source_facet_purpose']


@pytest.mark.parametrize('case', GOLD, ids=lambda case: case['id'])
def test_independent_source_condition_units_keep_subject_and_material(case):
    row = advert(case['source']['description'], tags=case['source']['tags'])
    room = 'small' if case['source']['room_scope'] == 'user_inspects_small_room_only' else None
    facet = next(facet for facet in room_comparison_facets(row, offer_room=room) if facet.feature == 'air_conditioning')
    units = tuple(unit for unit in facet.condition_units if unit.scope == 'selected_room')
    for expected in case['expected']['deliver_exact_source_spans']:
        if '空调' in expected['quote']:
            assert any(unit.field == expected['field'] and unit.span == tuple(expected['span'])
                and unit.quote == expected['quote'] for unit in units)
    if case['id'] in {'SF12', 'SF15'}:
        assert not units and facet.status == 'unknown'
    if case['id'] == 'SF13':
        assert all('24' not in unit.quote for unit in units)
    if case['id'] == 'SF14':
        assert all('$5' not in unit.quote for unit in units)
        assert 'extra_fee' in facet.unknown_usage_aspects


def with_source(case):
    tools, selected, other = quoted_tools()
    raw = case['source']['description']
    other = other.model_copy(update={'description': raw,
        'advisor_evidence': advert(raw, tags=case['source']['tags']).advisor_evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings': (selected, other)})
    tools.observations['ads']['listings'][-1]['description'] = raw
    original = tools.decision(selected)
    other_decision = decision_evidence(other, cooking_state())
    tools.decision = lambda row: original if row.listing_id == selected.listing_id else other_decision
    tools.message = case['user_message']
    return tools, selected, other


@pytest.mark.parametrize('case', [case for case in GOLD if case['id'] in {
    'SF01', 'SF02', 'SF03', 'SF04', 'SF09', 'SF10', 'SF11', 'SF12', 'SF13', 'SF15', 'SF16'}], ids=lambda case: case['id'])
def test_actual_ordinary_compiler_and_final_contract_preserve_requested_material(case):
    tools, selected, other = with_source(case)
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    answer = bind_execution_evidence(answer, tools)
    validate_answer(answer, tools)
    assert source_facet_delivery_complete(answer, tools)
    for expected in case['expected']['deliver_exact_source_spans']:
        if '空调' in expected['quote']:
            assert expected['quote'] in answer.reply
    assert answer.listing_ids == (selected.listing_id,) and other.listing_id not in answer.listing_ids
    if case['id'] in {'SF12', 'SF15'}:
        assert '待核实' in answer.reply or '尚未' in answer.reply


@pytest.mark.parametrize('modifier', ['具体', '非常具体地', '稍微详细地', '尽量清楚地'])
def test_neutral_output_manner_is_not_an_enumerated_permission_word(modifier):
    assert requested_source_facets(f'请{modifier}说明已读广告的空调条件。')
    assert not requested_source_facets(f'请不要{modifier}说明已读广告的空调条件。')
    assert not requested_source_facets(f'广告写：请{modifier}说明空调条件。')
    assert not requested_source_facets(f'假设以后请{modifier}说明空调条件。')
    assert not requested_source_facets(f'请不再{modifier}说明空调条件。')


@pytest.mark.parametrize('raw', [
    '空调每晚8小时，on timer。风扇全天24小时，超额$5/hour。',
    '空调每晚8小时；风扇全天24小时；超额$5/hour。',
    '空调每晚8小时，做饭每天24小时，超额$5/hour。',
])
def test_equipment_or_topic_change_ends_parallel_policy(raw):
    row = advert(raw)
    facet = next(facet for facet in room_comparison_facets(row) if facet.feature == 'air_conditioning')
    assert all('24' not in unit.quote and '$5' not in unit.quote for unit in facet.condition_units)
    assert 'extra_fee' in facet.unknown_usage_aspects


@pytest.mark.parametrize('raw', ['空调每晚8小时，on timer，额外收费。',
    '空调每晚8小时，on timer，额外$5。'])
def test_missing_fee_amount_or_period_is_unknown_not_inferred_hourly(raw):
    facet = next(facet for facet in room_comparison_facets(advert(raw)) if facet.feature == 'air_conditioning')
    assert 'extra_fee' not in facet.unknown_usage_aspects
    assert 'extra_fee_rate' in facet.unknown_usage_aspects


def test_final_contract_rejects_a_newly_bound_partial_hour_quote_not_just_stale_hash():
    case = next(case for case in GOLD if case['id'] == 'SF02')
    tools, selected, other = with_source(case)
    original = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    assert source_facet_delivery_complete(original, tools)
    manifest = next(value for value in tools._source_facet_delivery_manifests.values()
        if value.payload_sha256 in tools._source_facet_delivery_manifests)
    # Simulate a defective server presentation transform with fresh exact source
    # quotation authority. Its known timer/fee is NOT satisfied by honest words
    # saying "unknown", nor by the presence of an hour-only quote.
    text = '来源空调原话：“空调仅限晚上8小时”；定时器及费用尚未核实。'
    partial = original.model_copy(update={'reply': text, 'travel_references': (), 'route_plans': ()})
    raw_start = other.description.index('空调')
    item = occurrence(other, 'ads', 'description', raw_start, raw_start + len('空调仅限晚上8小时'), text.index('空调仅限'))
    issue_source_quotations(partial, tools, (item,))
    drafts = tuple(replace(draft, region_texts=(text,), unknown_region_texts=(text,),
        reply_regions=((0, len(text), text),)) for draft in manifest.drafts)
    issue_source_facet_delivery(partial, tools, drafts, scope_ids=manifest.scope_ids)
    assert not source_facet_delivery_complete(partial, tools)
    with pytest.raises(ValueError, match='SOURCE_FACET_DELIVERY_INCOMPLETE'):
        validate_source_facet_delivery(partial, tools)


def test_owned_comparison_keeps_complete_source_policy_without_fit_or_execution():
    tools, rows = factual_tools()
    raw = '普通房不可以煮。空调仅限晚上8小时，on timer，超额冷气费$5/hour。'
    row = rows[1].model_copy(update={'description': raw,
        'advisor_evidence': advert(raw).advisor_evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings': (rows[0], row)})
    tools.message += '请具体说明已读广告的空调使用时段、定时器和额外冷气费。'
    answer = owned_source_comparison(tools)
    assert answer is not None and raw.split('。', 1)[1] in answer.reply
    assert not answer.listing_ids and not answer.travel_references
    validate_answer(bind_execution_evidence(answer, tools), tools)
    assert source_facet_delivery_complete(answer, tools)


def test_bounded_completion_delivers_same_source_material_but_never_admits_over_goal_routes():
    from test_rental_decision_coverage import gold_tools

    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.services.rental_completion_delivery import completion_evidence_answer
    tools, rows = gold_tools()
    policy = '空调每晚最多8小时，必须on timer，超时冷气费$5/hour。'
    raw = rows[0].description + '。' + policy
    row = rows[0].model_copy(update={'description': raw,
        'advisor_evidence': inspect_candidate(title=rows[0].title, description=raw, listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, *rows[1:])})
    tools.observations['ads']['listings'][0]['description'] = raw
    tools.message += '。请具体说明已读广告的空调使用时段、定时器和额外冷气费。'
    answer = completion_evidence_answer(tools)
    assert answer is not None and policy in answer.reply and not answer.listing_ids
    answer = bind_execution_evidence(answer, tools)
    validate_answer(answer, tools)
    assert source_facet_delivery_complete(answer, tools)
    assert '不建议选择' in answer.reply and len(answer.travel_references) == 2
    tools.observations[answer.travel_references[0].source]['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    with pytest.raises(ValueError, match='EXPIRED'):
        validate_answer(answer, tools)


def test_paused_original_source_read_has_same_material_manifest_and_exact_scope():
    from test_rental_source_consultation import add_read, source_fixture

    from api.services.rental_source_consultation import source_consultation_quote
    tools, rows = source_fixture()
    policy = '空调仅限晚上8小时，on timer，超额冷气费$5/hour。'
    rows[0].description = '普通房980/月。' + policy
    for row in rows:
        add_read(tools, row)
    tools.message = '暂停，只核对第一套广告原文。请具体说明该广告的空调使用时段、定时器和额外冷气费。'
    answer = source_consultation_quote(tools)
    assert answer and policy in answer.reply and answer.listing_ids == (rows[0].listing_id,)
    answer = bind_execution_evidence(answer, tools, search_paused=True)
    validate_answer(answer, tools)
    assert source_facet_delivery_complete(answer, tools)


def test_historical_rationale_material_keeps_original_view_and_current_owner_separate():
    from test_rental_response_delivery import historical_fixture

    from api.services.rental_response_delivery import retained_response_answer
    tools, selected, other = historical_fixture()
    view = tools.retained_response_evidence.view
    policy = '空调仅限晚上8小时，on timer，超额冷气费$5/hour。'
    raw = '普通房不可以煮。' + policy
    other = other.model_copy(update={'description': raw, 'advisor_evidence': advert(raw, tags=('可煮',)).advisor_evidence})
    view.search_result = view.search_result.model_copy(update={'listings': (selected, other)})
    view.observations['ads']['listings'][-1]['description'] = raw
    original = view.decision(selected)
    decision = decision_evidence(other, cooking_state())
    view.decision = lambda row: original if row.listing_id == selected.listing_id else decision
    tools.message += '请具体说明此前已读来源的空调使用时段、定时器和额外冷气费。'
    answer = retained_response_answer(tools)
    assert answer and policy in answer.reply and not answer.listing_ids
    validate_answer(answer, tools)
    assert source_facet_delivery_complete(answer, view, owner_tools=tools)
