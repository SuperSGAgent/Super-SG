"""Independent synthetic selection invariants, including order permutations."""
import itertools
import json
from decimal import Decimal
from pathlib import Path

import pytest

from api.domain.rental_portfolio_selection import (
    PortfolioOption,
    SelectionObjective,
    select_portfolio,
)

GOLD = json.loads((Path(__file__).parent / 'fixtures/preference_selection_gold.json').read_text())


@pytest.mark.parametrize('case', GOLD['cases'], ids=lambda case: case['id'])
def test_independent_source_bound_selection_invariants_and_permutations(case):
    objective = SelectionObjective(priority='price' if case['priority'] == 'economy' else case['priority'],
        count=2, budget=Decimal(case['budget']), hard_reference_minutes=case.get('hard_reference_minutes'),
        hard_private_bathroom=case.get('hard_private_bathroom', False), require_measured=True, explicit_priority=True)
    options = [PortfolioOption(key=row['id'], monthly_household_sgd=Decimal(row['monthly_household_sgd']),
        reference_minutes=row['reference_minutes'], compatible=row['compatible'],
        positive_features=frozenset(feature for feature in row['quality'] if not feature.endswith('_unknown')),
        private_bathroom=row.get('private_bathroom'),
        price_scope_verified=row.get('price_basis') != 'per_person_bed', reference_scenario='same-owned-query') for row in case['candidates']]
    for permutation in itertools.permutations(options):
        result = select_portfolio(permutation, objective, explicit_user_ids=case.get('explicit_user_ids'))
        expected = case.get('expected_automatic_ids', case.get('expected_comparison_ids'))
        if expected is not None:
            assert result.selected_ids == tuple(expected)
        if case['id'] == 'P08':
            assert result.selected_ids == ('A', 'B') and result.quality_tradeoff_ids == ('C',)
        assert set(result.selected_ids) <= {option.key for option in options}
        audit = result.audit()
        assert audit['selected_ids'] == list(result.selected_ids)
        assert 'not_global_optimum' in audit['claim_scope']


def test_different_reference_queries_do_not_silently_become_closeness_ranking():
    options = [PortfolioOption('a', Decimal(1000), 20, reference_scenario='today'),
        PortfolioOption('b', Decimal(500), 10, reference_scenario='tomorrow')]
    result = select_portfolio(options, SelectionObjective('commute', 2, require_measured=True))
    assert not result.selected_ids
    assert all(reason == 'reference_scenarios_not_comparable' for _, reason in result.omissions)
