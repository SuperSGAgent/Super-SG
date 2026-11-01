"""Residence binds coordinated human cardinality; other companions are not people proof."""
import json
from pathlib import Path

import pytest
from test_household_dimension_evidence import (
    test_authored_household_dimensions_through_shared_staging as check_staging,
)

GOLD = json.loads((Path(__file__).parent / 'fixtures/co_resident_coordination_gold.json').read_text())


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
@pytest.mark.parametrize('business', [True, False])
def test_independent_co_resident_cardinality_through_both_shared_paths(case, business):
    check_staging(case, business)
