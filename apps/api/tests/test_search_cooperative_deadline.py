"""Search checks original caller budget before work and bounded CPU chunks."""
import pytest

from api.domain.search import ListingSearchRequest
from api.services.comparison_deadline import (
    ComparisonDeadline,
    ComparisonWorkStopped,
    comparison_scope,
    current_deadline,
)
from api.services.search import _deadline_items, search_listings


def test_expired_work_scope_starts_no_search_sql_and_always_restores_context():
    class NoSession:
        def __getattr__(self, name):
            raise AssertionError('Expired search must not touch SQL')
    deadline = ComparisonDeadline(1, clock=lambda: 0)
    with comparison_scope(deadline), pytest.raises(ComparisonWorkStopped):
        search_listings(NoSession(), ListingSearchRequest())
    assert current_deadline() is None


def test_cpu_assembly_stops_between_original_items_without_returning_a_partial_pool():
    now = [0.0]
    seen = []
    deadline = ComparisonDeadline(2.1, clock=lambda: now[0])
    with comparison_scope(deadline), pytest.raises(ComparisonWorkStopped):
        for item in _deadline_items(range(100)):
            seen.append(item)
            now[0] += .4
    assert seen == [0, 1, 2]
    assert current_deadline() is None
    assert list(_deadline_items(range(5))) == list(range(5))
