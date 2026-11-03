"""Optional extra references must leave primary observations deliverable.

Controlled clock/provider witnesses, not a replay of the original OneMap calls
or a hard-wall guarantee for SQL/encoding. Original deadlines never move.
"""
from types import SimpleNamespace

import pytest
from test_fair_reference_batch_v9 import Clock, candidates, observation

from api.services.commute_comparison import (
    MemoProvider,
    compare_candidates,
    refinement_start_window,
)
from api.services.comparison_deadline import ComparisonDeadline, comparison_scope


def test_small_optional_window_preserves_all_primary_routes_without_new_dispatch():
    clock = Clock()
    deadline = ComparisonDeadline(9, clock=clock)
    primary_ids = []

    def primary(row):
        primary_ids.append(row.listing_id)
        clock.value += 1.65
        return observation(row, 22)

    def optional(row):
        raise AssertionError('No full optional provider window remains')

    with comparison_scope(deadline):
        result = compare_candidates(candidates(), primary, seconds=9, clock=clock,
            refine=optional, minimum_refinement_work_seconds=6)
    assert primary_ids == list('ABCD')
    assert result['coverage']['measured_ids'] == list('ABCD')
    assert result['coverage']['complete'] and result['blocked_reason'] is None
    assert result['refinement_stop_reason'] == 'ROUTE.REFINEMENT_WINDOW_INSUFFICIENT'
    assert deadline.expires_at == 9 and clock.value == 6.6
    assert [child['reference_minutes'] for child in result['route_observations']] == [22] * 4


def test_ample_original_window_still_checks_optional_references_and_ranks_actual_results():
    clock = Clock()
    order = []

    def primary(row):
        order.append(row.listing_id + '.primary')
        clock.value += 1
        return observation(row, 22)

    def optional(row):
        order.append(row.listing_id + '.optional')
        clock.value += 1
        return observation(row, 5 if row.listing_id == 'D' else 15)

    with comparison_scope(ComparisonDeadline(20, clock=clock)):
        result = compare_candidates(candidates(), primary, seconds=20, clock=clock,
            refine=optional, minimum_refinement_work_seconds=6)
    assert order == [key + phase for phase in ('.primary', '.optional') for key in 'ABCD']
    assert result['ranked_reference_ids'][0] == 'D'
    assert result['refinement_stop_reason'] is None and clock.value == 8


def test_optional_window_does_not_mask_control_cancellation():
    clock = Clock()
    checks = []

    def primary(row):
        checks.append(row.listing_id)
        return observation(row, 22)

    def control():
        return len(checks) < 4

    with comparison_scope(ComparisonDeadline(9, clock=clock, control=control)):
        result = compare_candidates(candidates(), primary, seconds=9, clock=clock,
            refine=lambda row: None, minimum_refinement_work_seconds=20)
    assert result['blocked_reason'] == 'ROUTE.COMPARISON_CANCELLED'
    assert result['refinement_stop_reason'] is None


@pytest.mark.parametrize('bad_cap', [None, 0, -1, float('nan'), float('inf'), True, '3'])
def test_unknown_or_invalid_provider_cap_never_grants_an_optional_start(bad_cap):
    assert refinement_start_window(SimpleNamespace(timeout_seconds=bad_cap),
        SimpleNamespace(timeout_seconds=3)) is None
    result = compare_candidates(candidates(), lambda row: observation(row, 22),
        refine=lambda row: pytest.fail('Unknown original provider cap'),
        minimum_refinement_work_seconds=None)
    assert result['coverage']['measured_ids'] == list('ABCD')
    assert result['refinement_stop_reason'] == 'ROUTE.REFINEMENT_WINDOW_UNKNOWN'


def test_actual_wrappers_keep_configured_caps_not_clipped_remaining_time():
    from api.commute.providers import OneMapRouteProvider
    from api.enrichment.providers import OneMapAddressProvider
    from api.services.provider_cache import CachedAddressProvider
    from api.services.route_budget import BudgetedRouteProvider

    # Construction only: no database, transport, credential or cache read.
    addresses = MemoProvider(CachedAddressProvider(OneMapAddressProvider(timeout_seconds=3),
        bind=None, user_id='test-owner'), 'resolve')
    routes = MemoProvider(BudgetedRouteProvider(OneMapRouteProvider('', timeout_seconds=3),
        bind=None, user_id='test-owner', task_id=None), 'calculate')
    clock = Clock()
    clock.value = 7
    with comparison_scope(ComparisonDeadline(9, clock=clock)):
        assert refinement_start_window(addresses, routes) == 6


def test_cache_wait_default_does_not_invent_an_unknown_provider_http_cap():
    from api.services.provider_cache import CachedAddressProvider

    addresses = MemoProvider(CachedAddressProvider(SimpleNamespace(),
        bind=None, user_id='test-owner'), 'resolve')
    assert addresses.provider.timeout_seconds == .8  # Existing cache wait default.
    assert refinement_start_window(addresses, SimpleNamespace(timeout_seconds=3)) is None


def test_private_codec_keeps_excluded_proof_and_original_fallback_types():
    import json
    from dataclasses import dataclass
    from datetime import UTC, datetime
    from decimal import Decimal
    from enum import Enum
    from uuid import UUID

    from pydantic import BaseModel, Field

    from api.services.rental_task_lifecycle import json_value

    class Scope(str, Enum):
        OWNED = 'owned'

    class Payload(BaseModel):
        public: str
        proof: dict = Field(exclude=True)

    @dataclass
    class Evidence:
        proof: Payload

    uid = UUID(int=1)
    now = datetime(2026, 11, 2, tzinfo=UTC)
    value = Evidence(Payload(public='广告', proof={'scope': Scope.OWNED, 'uid': uid,
        'at': now, 'decimal': Decimal('1.20'), 'bytes': b'raw',
        'leaves': (None, False, 0, 1.25, 'complete source text')}))
    encoded = json_value(value)
    assert encoded == {'proof': {'public': '广告', 'proof': {'scope': 'owned',
        'uid': str(uid), 'at': str(now), 'decimal': '1.20', 'bytes': "b'raw'",
        'leaves': [None, False, 0, 1.25, 'complete source text']}}}
    assert json.loads(json.dumps(encoded)) == encoded
