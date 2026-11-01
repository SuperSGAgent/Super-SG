"""Explicit subgroups compose; unresolved relations do not fall back to subgroup totals."""
import json
from pathlib import Path

import pytest
from test_household_dimension_evidence import (
    test_authored_household_dimensions_through_shared_staging as check_staging,
)

from api.domain.preference_evidence_contract import _co_resident_count

GOLD = json.loads((Path(__file__).parent / 'fixtures/co_resident_subgroup_gold.json').read_text())


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
@pytest.mark.parametrize('business', [True, False])
def test_independent_subgroup_gold_through_both_shared_paths(case, business):
    check_staging(case, business)


@pytest.mark.parametrize('message', [
    '我和两只宠物一起入住', 'I will live with some friends',
    '我和两个人搬进新宿舍入住', 'I and two people will occupy our new accommodation',
])
def test_unresolved_co_resident_relation_is_not_absent(message):
    relation = _co_resident_count(message)
    assert relation.relation_present and relation.count is None


@pytest.mark.parametrize('message,expected', [
    ('妈妈和两个人一起入住', 3),
    ('My mother and two people will occupy the room', 3),
    ('我们和两个人一起入住', None),
    ('We and two people will occupy the room', None),
])
def test_coordination_boundary_is_not_limited_to_one_first_person_spelling(message, expected):
    relation = _co_resident_count(message)
    assert relation.relation_present and relation.count == expected
