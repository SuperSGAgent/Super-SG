"""Do not turn unrelated persistence failures into successful partial receipts."""
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from api.services.comparison_deadline import ComparisonStopped
from api.services.rental_task_lifecycle import read_deadline_stopped


@pytest.mark.parametrize(('remaining', 'sqlstate', 'expected'), [
    (0, None, True),
    (0, '08006', True),
    (.005, '57014', True),
    (.005, '55P03', True),
    (.011, '57014', False),
    (.011, '55P03', False),
    (.005, '08006', False),
    (3, None, False),
])
def test_database_failure_requires_same_expired_cutoff_or_owned_rounding_boundary(
    remaining, sqlstate, expected,
):
    original = RuntimeError('isolated database failure')
    original.sqlstate = sqlstate
    error = OperationalError('SELECT isolated_control', {}, original)
    deadline = SimpleNamespace(remaining=lambda: remaining)
    assert read_deadline_stopped(error, deadline) is expected
    assert not read_deadline_stopped(error, None)


def test_only_existing_structured_stop_and_database_errors_are_deadline_failures():
    deadline = SimpleNamespace(remaining=lambda: 0)
    assert read_deadline_stopped(ComparisonStopped(), deadline)
    assert not read_deadline_stopped(ValueError('bad observation'), deadline)
    assert not read_deadline_stopped(RuntimeError('other internal failure'), deadline)
