"""Same evidence/current assessments; bounded literal reuse and atomic decode."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_advisor_ranking import inventory
from test_rental_advice_delivery import fixture
from test_rental_task_lifecycle_v2 import tools_for

from api.services.comparison_deadline import (
    ComparisonDeadline,
    ComparisonStopped,
    comparison_scope,
    current_deadline,
    work_checkpoint,
)
from api.services.rental_task_lifecycle import (
    _apply_observation,
    _ObservationDeadline,
    apply_observation,
    observation_snapshot,
)


def observed_pool():
    tools = tools_for()
    prior, row, _ = fixture()
    tools.state = tools.original = prior.state
    tools.user_reports = ('实际只有我一人入住，我不吸烟，没有宠物。',)
    tools.search_result = inventory(*(row.model_copy(update={'listing_id': uuid4(),
        'observation_id': uuid4()}) for _ in range(12)))
    from api.domain.preference_identity import state_identity
    tools.search_identity = state_identity(tools.state)
    tools.observed_listing_ids = {row.listing_id for row in tools.search_result.listings}
    tool = SimpleNamespace(id=uuid4(), tool_name='listings.search', result={
        'status': 'succeeded', 'listings': [{'listing_id': str(row.listing_id)} for row in tools.search_result.listings],
        '_rental_observation': observation_snapshot(tools)})
    return tools, tool


def test_pool_hydration_reuses_only_literal_producer_and_keeps_exact_assessment_output(monkeypatch):
    from api.domain import rental_decision
    calls = []
    original = rental_decision._uncached_reported_roommate
    def produce(reports, *, accepted=()):
        calls.append((tuple(reports), tuple(accepted)))
        return original(reports, accepted=accepted)
    monkeypatch.setattr(rental_decision, '_uncached_reported_roommate', produce)
    tools, tool = observed_pool()
    _apply_observation(tools, tool, source_id='source')
    expected = tools.task_state.progressive.model_dump()
    expected_decisions = tuple(tools.decision(row).model_dump() for row in tools.search_result.listings)
    unscoped = len(calls)
    assert unscoped > 1
    calls.clear()
    apply_observation(tools, tool, source_id='source')
    assert tools.task_state.progressive.model_dump() == expected
    assert tuple(tools.decision(row).model_dump() for row in tools.search_result.listings) == expected_decisions
    scoped = len(calls)
    assert 0 < scoped < unscoped
    calls.clear()
    apply_observation(tools, tool, source_id='source')
    assert len(calls) == scoped  # No literal cache survives a later decode/request.


def test_slow_hydration_is_atomic_under_original_absolute_deadline(monkeypatch):
    from api.services import rental_task_lifecycle as lifecycle
    tools, tool = observed_pool()
    original_sources = dict(tools.sources)
    original_state = tools.task_state
    now = [0.0]
    deadline = ComparisonDeadline(5.0, clock=lambda: now[0])
    decode = lifecycle._apply_observation
    def late(*args, **kwargs):
        decode(*args, **kwargs)
        now[0] = 5.0
    monkeypatch.setattr(lifecycle, '_apply_observation', late)
    with comparison_scope(deadline), pytest.raises(ComparisonStopped):
        apply_observation(tools, tool, source_id='late')
    assert tools.task_state == original_state and tools.sources == original_sources
    assert current_deadline() is None and deadline.expires_at == 5.0


def test_returned_result_validation_uses_existing_terminal_reserve_not_new_work_time():
    now = [4.5]
    deadline = ComparisonDeadline(5.0, clock=lambda: now[0])
    with comparison_scope(deadline), pytest.raises(ComparisonStopped):
        work_checkpoint()  # New route work has stopped at the reserve boundary.
    terminal = _ObservationDeadline(deadline)
    with comparison_scope(terminal):
        work_checkpoint()  # Pure recorded-result decoding can still settle.
        assert terminal.remaining() == .5
        now[0] = 5.0
        with pytest.raises(ComparisonStopped):
            work_checkpoint()
    assert deadline.expires_at == 5.0 and current_deadline() is None
