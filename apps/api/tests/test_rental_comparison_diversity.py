"""Independent ad-family evidence and source-grounded comparison tradeoffs."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_advice_delivery import fixture
from test_rental_source_consultation import add_read, source_fixture

from api.commute.answer_validation import validate_travel_answer
from api.domain.conversation_agent import AgentStep
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.services.candidate_pool import comparison_ids, shortlist_rows
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_ad_families import likely_advertisement_family
from api.services.rental_advice_comparison import comparison_text
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_bound_advice,
    source_bound_advice_subset,
)
from api.services.rental_source_consultation import source_consultation_quote

COPY = ('普通房单人1300/月，男女不限，无屋主同住。房间家具齐全，床衣柜桌椅可用。'
        '生活配套方便，社区环境安静。房内空调风扇齐全，公共厨房保持清洁。'
        '公共空间采光良好，楼下配套方便，房间与客厅均有常用照明和家具。')


def comparison_fixture(*, count=3):
    tools, first, _ = fixture(quote=COPY, offer_quote='普通房单人1300/月', amount=1300)
    rows = []
    for i in range(count):
        text = COPY
        row = first.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
            'title': '普通房出租广告' if i < 2 else f'另一地区普通房广告{i}',
            'address': 'BLK 28 Kelantan Road' if i < 2 else f'Other Road {i}',
            'description': text, 'advisor_evidence': inspect_candidate(title='普通房出租',
                description=text, listing_type='room', metadata={})})
        rows.append(row)
    tools.search_result = tools.search_result.model_copy(update={'listings': tuple(rows), 'total': len(rows)})
    tools.observed_listing_ids = {r.listing_id for r in rows}
    tools.source_listing_ids = {'ads': tools.observed_listing_ids.copy()}
    tools.sources = {'ads': {'tool': 'listings.search'}}
    original = deepcopy(tools.observations['route'])
    original['destination_reference']['address'] = 'NUS University Hall address'
    tools.observations = {'ads': {'tool': 'listings.search', 'status': 'succeeded',
        'binding': {'task_id': str(tools.task_id)}, 'catalog_revision': 'catalog-current',
        'listings': [{'listing_id': str(row.listing_id), 'observation_id': str(row.observation_id),
                      'source_excerpt': row.description} for row in rows]}}
    for index, row in enumerate(rows):
        handle = f'route-{index}'
        route = deepcopy(original)
        route['listing'] = {'listing_id': str(row.listing_id), 'observation_id': str(row.observation_id)}
        route['binding'].update(listing_id=str(row.listing_id), observation_id=str(row.observation_id))
        route['route']['itineraries'][0]['total_seconds'] = 1800 if index == 0 else 1200
        tools.observations[handle] = route
        tools.sources[handle] = {'tool': 'commute.check'}
        tools.source_listing_ids[handle] = {row.listing_id}
    tools.decision = lambda row: decision_evidence(row, tools.state)
    return tools, rows


def test_high_similarity_same_address_quote_terms_is_family_not_room_identity():
    _, rows = comparison_fixture()
    assert rows[0].listing_id != rows[1].listing_id
    assert likely_advertisement_family(rows[0], rows[1])
    assert not likely_advertisement_family(rows[0], rows[2])


@pytest.mark.parametrize('change', ['price', 'rule', 'window', 'room', 'room_number', 'unknown_price', 'short_copy', 'charge'])
def test_same_address_or_similar_boilerplate_never_merges_distinct_terms(change):
    _, rows = comparison_fixture()
    first, second = rows[:2]
    if change == 'price':
        second = second.model_copy(update={'monthly_rent_sgd': 1400})
    elif change == 'rule':
        second = second.model_copy(update={'description': COPY.replace('男女不限', '只限女生')})
    elif change == 'window':
        first = first.model_copy(update={'description': COPY + '有窗。'})
        second = second.model_copy(update={'description': COPY + '无窗。'})
    elif change == 'room':
        second = second.model_copy(update={'title': '主人房出租'})
    elif change == 'room_number':
        first = first.model_copy(update={'title': 'Common room A'})
        second = second.model_copy(update={'title': 'Common room B'})
    elif change == 'unknown_price':
        second = second.model_copy(update={'monthly_rent_sgd': None})
    elif change == 'short_copy':
        first = first.model_copy(update={'description': '普通房1300/月'})
        second = second.model_copy(update={'description': '普通房1300/月'})
    else:
        first = first.model_copy(update={'description': COPY + '电费30。'})
        second = second.model_copy(update={'description': COPY + '电费300。'})
    assert not likely_advertisement_family(first, second)


def test_family_uses_one_comparison_slot_and_fills_other_observed_options():
    tools, rows = comparison_fixture(count=5)
    tools.observations = {'ads': tools.observations['ads']}
    selected = shortlist_rows(tools)
    assert selected == [rows[0], *rows[2:]]
    assert comparison_ids(AgentStep(action='answer', reply='比较', listing_ids=(rows[0].listing_id, rows[1].listing_id)),
        tools) == tuple(row.listing_id for row in selected)
    assert len(tools.search_result.listings) == 5


def test_render_dedup_only_selected_subset_is_canonical_and_never_substitutes():
    tools, rows = comparison_fixture()
    before = deepcopy(tools.observations)
    answer, omitted = source_bound_advice_subset(tools,
        listing_ids=(rows[0].listing_id, rows[1].listing_id))
    assert answer.listing_ids == (rows[0].listing_id,)
    assert omitted == (rows[1].listing_id,)
    assert rows[2].listing_id not in answer.listing_ids
    assert '一组线索' in answer.reply and '未确认是否同一间实体房间' in answer.reply
    assert is_canonical_source_advice(answer, tools)
    validate_travel_answer(answer, tools, identity=tools.search_identity)
    assert tools.observations == before


def test_already_measured_family_member_does_not_spend_another_comparison_slot():
    tools, rows = comparison_fixture(count=5)
    tools.observations = {key: value for key, value in tools.observations.items()
        if key in {'ads', 'route-0'}}
    assert shortlist_rows(tools) == rows[2:]
    pending = comparison_ids(AgentStep(action='answer', reply='继续比较',
        listing_ids=(rows[1].listing_id,)), tools)
    assert pending == tuple(row.listing_id for row in rows[2:])


def test_normal_binding_preserves_family_omission_ledger_and_final_subset():
    tools, rows = comparison_fixture()
    tools.notes = {}
    answer = bind_execution_evidence(AgentStep(action='answer', intent='preview', reply='比较这些选择',
        listing_ids=(rows[0].listing_id, rows[1].listing_id), citations=('ads',)), tools)
    assert answer.listing_ids == (rows[0].listing_id,)
    assert tools.source_advice_family_omitted_ids == (rows[1].listing_id,)
    assert tools.source_advice_omitted_ids == (rows[1].listing_id,)
    validate_answer(answer, tools)


def test_index_only_or_unobserved_sibling_cannot_generate_family_disclosure():
    tools, rows = comparison_fixture()
    tools.observations['ads']['listings'] = [tools.observations['ads']['listings'][0]]
    tools.observations['ads']['candidate_index'] = [{'listing_id': str(rows[1].listing_id),
        'observation_id': str(rows[1].observation_id)}]
    answer = source_bound_advice(tools, listing_ids=(rows[0].listing_id,))
    assert '一组线索' not in answer.reply
    assert is_canonical_source_advice(answer, tools)


def test_typed_comparison_uses_window_unknown_bed_source_and_same_scenario_route():
    tools, rows = comparison_fixture()
    one = rows[0].model_copy(update={'description': COPY + '有窗户。'})
    other = rows[2].model_copy(update={'description': COPY + 'Queen 大床。独立一间浴室和一间厕所在厨房。'})
    one = one.model_copy(update={'advisor_evidence': inspect_candidate(title=one.title,
        description=one.description, listing_type='room', metadata={})})
    other = other.model_copy(update={'advisor_evidence': inspect_candidate(title=other.title,
        description=other.description, listing_type='room', metadata={})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (one, rows[1], other)})
    answer = source_bound_advice(tools, listing_ids=(one.listing_id, other.listing_id))
    assert '实际取舍' in answer.reply and '不等于没有' in answer.reply
    assert 'Queen 大床' in answer.reply and '不代表房间面积' in answer.reply
    assert '是否房内' in answer.reply and '不据此认定套内独卫' in answer.reply
    assert '已测参考行程比' in answer.reply
    assert '第2项的已测参考行程比第1项短' in answer.reply
    assert '第2项广告明确写无窗' not in answer.reply
    assert is_canonical_source_advice(answer, tools)
    validate_travel_answer(answer, tools, identity=tools.search_identity)


def test_source_inspection_keeps_every_requested_id_even_for_identical_copy():
    tools, rows = source_fixture()
    for row in rows:
        row.description = COPY
        add_read(tools, row)
    quote = source_consultation_quote(tools)
    assert quote.listing_ids == tuple(row.listing_id for row in rows)


@pytest.mark.parametrize('fault', ['time', 'mode', 'destination_address', 'label_only'])
def test_route_contrast_requires_same_nonempty_actual_scenario_and_full_reference(fault):
    tools, rows = comparison_fixture()
    a, b = deepcopy(tools.observations['route-0']), deepcopy(tools.observations['route-2'])
    if fault == 'time':
        a['route']['travel_at'] = b['route']['travel_at'] = None
    elif fault == 'mode':
        a['route']['mode'] = b['route']['mode'] = None
    elif fault == 'label_only':
        a['destination_reference'] = b['destination_reference'] = {'label': 'NUS'}
    else:
        b['destination_reference']['address'] = 'Different campus building, same NUS label'
    entries = [(rows[0], None, None, None, SimpleNamespace(observation=a, minutes=30)),
               (rows[2], None, None, None, SimpleNamespace(observation=b, minutes=20))]
    assert '已测参考行程比' not in comparison_text(entries)


def test_exact_two_family_members_remain_partial_without_third_replacement():
    tools, rows = comparison_fixture()
    tools.message = '请先比较两套的房间条件和公共交通'
    answer, omitted = source_bound_advice_subset(tools, listing_ids=tuple(row.listing_id for row in rows))
    assert answer and answer.listing_ids == (rows[0].listing_id,)
    assert omitted == (rows[1].listing_id,)
    assert '仅1项' in answer.reply and '比较尚未完成' in answer.reply
    assert rows[2].address not in answer.reply
    assert is_canonical_source_advice(answer, tools)
    validate_answer(answer, tools)


@pytest.mark.parametrize('count', [2, 3])
def test_timeout_subset_binding_keeps_only_final_family_route_proof(count):
    tools, rows = comparison_fixture()
    tools.message = f'请比较{count}套房源'
    original = deepcopy(tools.observations)
    answer, omitted = source_bound_advice_subset(tools,
        listing_ids=tuple(row.listing_id for row in rows))
    assert answer is not None and omitted == (rows[1].listing_id,)
    bound = bind_execution_evidence(answer, tools)
    assert is_canonical_source_advice(bound, tools)
    validate_answer(bound, tools)
    assert len(bound.listing_ids) == count - 1 and '比较尚未完成' in bound.reply
    assert 'route-1' not in bound.citations
    assert all(ref.source != 'route-1' for ref in bound.travel_references)
    assert all(plan.source != 'route-1' for plan in bound.route_plans)
    assert tools.observations == original


def test_normal_final_and_canonical_bound_ids_and_prose_before_rendering():
    tools, rows = comparison_fixture()
    rows[1] = rows[1].model_copy(update={'address': 'Independent Road 1'})
    tools.search_result = tools.search_result.model_copy(update={'listings': tuple(rows)})
    tools.message = '请比较两套房源的房间条件和公共交通，不要多于两套'
    final = AgentStep(action='answer', intent='preview', reply='Untrusted three-property prose',
        listing_ids=tuple(row.listing_id for row in rows), citations=('ads',))
    answer = bind_execution_evidence(final, tools)
    assert answer.listing_ids == tuple(row.listing_id for row in rows[:2])
    assert rows[2].address not in answer.reply and '3.' not in answer.reply
    assert len(answer.travel_references) == 2 and len(answer.route_plans) == 2
    assert is_canonical_source_advice(answer, tools)
    validate_answer(answer, tools)
    assert tools.source_advice_count_omitted_ids == (rows[2].listing_id,)
    assert rows[2].listing_id not in getattr(tools, 'source_advice_family_omitted_ids', ())
