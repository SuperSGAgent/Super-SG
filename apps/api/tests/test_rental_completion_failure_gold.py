"""Captured source/provider gold, independent of generated reply-validity flags."""
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from test_rental_advice_delivery import fixture, preference

from api.domain.candidate_discovery import ComparisonHistory
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.room_quality import room_source_claims
from api.services.candidate_pool import assessment
from api.services.conversation_context import completed_comparison_groups
from api.services.rental_advice_comparison import comparison_text
from api.services.rental_completion import (
    blocked_answer,
    completion_failure_kind,
    controlled_route_failure,
)
from api.services.rental_progressive_gate import validate_personalized_delivery

GOLD = json.loads((Path(__file__).parent / 'fixtures/rental_completion_gold.json').read_text())


def mixed_current():
    tools, first, _ = fixture()
    tools.state = PreferenceState(revision=tools.state.revision,
        values=(*tools.state.values, preference('commute.max_minutes', 30)))
    tools.search_identity = state_identity(tools.state)
    batch = deepcopy(GOLD['comparison'])
    batch.update(tool='commute.compare', preference_identity=tools.search_identity,
        catalog_revision='catalog-current')
    rows = []
    for child in batch['route_observations']:
        row = first.model_copy(update={'listing_id': UUID(child['listing']['listing_id']),
            'observation_id': UUID(child['listing']['observation_id'])})
        rows.append(row)
        child['preference_identity'] = tools.search_identity
        if child.get('binding'):
            child['binding'].update(task_id=str(tools.task_id), catalog_revision='catalog-current')
        child['tool'] = 'commute.check'
        if child.get('measured_reference_route'):
            child['route'] = {'expires_at': (datetime.now(UTC)+timedelta(minutes=5)).isoformat()}
    tools.search_result = tools.search_result.model_copy(update={'listings': tuple(rows), 'total': 3})
    tools.observations = {'ads': tools.observations['ads'], 'batch': batch,
        **{f'route-{i}': ch for i, ch in enumerate(batch['route_observations'])}}
    tools.observed_listing_ids = {row.listing_id for row in rows}
    return tools, rows, batch


def test_captured_mixed_measured_over_limit_and_local_budget_is_not_provider_outage():
    tools, _, _ = mixed_current()
    answer = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_UNAVAILABLE')
    assert completion_failure_kind(tools) == 'local_limit'
    assert '调用或并发限制' in answer.reply
    assert '已排除' in answer.reply and '通勤硬上限' in answer.reply
    assert not answer.listing_ids and '不代表没有房源' in answer.reply
    assert '服务这次没有返回' not in answer.reply
    validate_personalized_delivery(answer, tools)


@pytest.mark.parametrize('change', ['foreign', 'different_state', 'different_catalog', 'expired'])
def test_failure_explanation_does_not_reuse_unbound_or_stale_calls(change):
    tools, _, batch = mixed_current()
    tools.observations = {'batch': batch}
    if change == 'foreign':
        batch['binding'] = {'task_id': str(uuid4())}
    elif change == 'different_state':
        batch['preference_identity'] = 'old-state'
    elif change == 'different_catalog':
        batch['catalog_revision'] = 'old-catalog'
        for child in batch['route_observations']: child['binding'] = {}
    else:
        for child in batch['route_observations']:
            child['route'] = {'expires_at': '2000-01-01T00:00:00+00:00'}
    assert completion_failure_kind(tools) is None
    assert '调用或并发限制' not in blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_UNAVAILABLE').reply


def test_zero_candidate_calls_unresolved_shared_destination_asks_for_place_not_continue():
    tools, _, _ = mixed_current()
    tools.search_locality = None
    tools.observations = {'failed': {'tool': 'commute.compare', 'status': 'failed',
        'code': 'ROUTE.DESTINATION_REFERENCE_UNRESOLVED', 'route_observations': []}}
    answer = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
    assert answer.intent == 'ask'
    assert completion_failure_kind(tools) == 'destination_unresolved'
    assert '英文名称' in answer.reply and '不需要具体楼栋' in answer.reply
    assert '调用' not in answer.reply and not answer.listing_ids


def test_actual_auth_failure_remains_distinct_and_empty_unproven_data_not_outage():
    tools, _, batch = mixed_current()
    batch['route_observations'][1]['reason'] = 'ROUTE.PROVIDER_AUTHENTICATION_FAILED'
    assert completion_failure_kind(tools) == 'authentication_failed'
    assert '认证' in blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_UNAVAILABLE').reply
    tools.observations = {}
    assert completion_failure_kind(tools) is None
    assert '认证' not in blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_UNAVAILABLE').reply


def test_captured_locally_denied_candidates_remain_pending_next_turn_without_retry_now():
    tools, rows, batch = mixed_current()
    before = deepcopy(batch)
    groups = completed_comparison_groups(batch, task_id=tools.task_id, identity=tools.search_identity)
    assert groups == {'catalog-current': [str(rows[0].listing_id)]}
    assert batch == before
    current = assessment(tools)
    assert current.checked_routes == 1 and not current.continuation_ids
    tools.comparison_history = (ComparisonHistory(preference_identity=tools.search_identity,
        catalog_revision='catalog-current', listing_ids=tuple(groups['catalog-current'])),)
    tools.observations = {}
    report = assessment(tools)
    assert set(report.continuation_ids) == {str(row.listing_id) for row in rows[1:]}
    batch['route_observations'][1]['reason'] = 'ROUTE.NO_ROUTE_FOUND'
    assert str(rows[1].listing_id) in completed_comparison_groups(batch,
        task_id=tools.task_id, identity=tools.search_identity)['catalog-current']


def test_actual_queen_street_bus_terminal_is_not_bed_type_but_holland_queen_bed_is():
    queen = SimpleNamespace(title='', description=GOLD['queen_street_source'])
    holland = SimpleNamespace(title='', description=GOLD['holland_bed_source'])
    assert 'Queen Street 巴士总站' in queen.description
    assert not any(c.interpretation == 'bed_size_not_room_area' for c in room_source_claims(queen))
    bed = next(c for c in room_source_claims(holland) if c.interpretation == 'bed_size_not_room_area')
    assert bed.quote == 'Queen 大床'
    assert getattr(holland, bed.field)[bed.span[0]:bed.span[1]] == bed.quote
    _, row, _ = fixture()
    entries = [(row.model_copy(update={'description': queen.description}), None, None, None, None),
        (row.model_copy(update={'description': holland.description}), None, None, None, None)]
    text = comparison_text(entries)
    assert '第1项广告床型为“Queen' not in text
    assert '第2项广告床型为“Queen bed”' in text and '原文“Queen 大床”' in text
    assert '不代表房间面积' in text


@pytest.mark.parametrize('text', ['Queen Street', 'Queen size street', 'Queenstown', 'King George Avenue', 'no Queen bed'])
def test_unassociated_or_negated_size_word_never_becomes_positive_bed_claim(text):
    assert not room_source_claims(SimpleNamespace(title='', description=text))


def test_known_failure_does_not_block_current_renderable_measured_eligible_subset():
    tools, row, _ = fixture()
    other = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4()})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row, other), 'total': 2})
    tools.observations['denied'] = {'tool': 'commute.check', 'status': 'unavailable',
        'preference_identity': tools.search_identity, 'reason': 'ROUTE.CALL_BUDGET_EXHAUSTED',
        'listing': {'listing_id': str(other.listing_id), 'observation_id': str(other.observation_id)},
        'binding': {'task_id': str(tools.task_id), 'catalog_revision': 'catalog-current'}}
    assert completion_failure_kind(tools) == 'local_limit'
    assert controlled_route_failure(tools) is None
    tools.observations['route']['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    controlled, kind = controlled_route_failure(tools)
    assert kind == 'local_limit' and not controlled.listing_ids


@pytest.mark.parametrize('mode', ['paused', 'source_only', 'browse', 'foreign_failure'])
def test_terminal_failure_cannot_replace_source_inspection_or_unproven_outcome(mode):
    tools, _, batch = mixed_current()
    if mode == 'paused':
        tools.search_paused = True
    elif mode == 'source_only':
        tools.search_is_partial = True
    elif mode == 'browse':
        tools.message = '先看看现有广告，预算和人数暂时没定，不用当成适合我的推荐'
    else:
        tools.observations = {'foreign': dict(batch, binding={'task_id': str(uuid4())})}
    assert controlled_route_failure(tools) is None
