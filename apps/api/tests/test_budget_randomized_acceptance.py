"""Seeded, reproducible budget-policy acceptance across independent stages."""
import random
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_advisor_ranking import candidate, inventory, preferences
from test_target_budget_value import state

from api.domain.advisor_ranking import rank_search_result
from api.domain.budget_value import nonbudget_losses
from api.domain.preferences import PreferenceValue
from api.domain.rental_portfolio_selection import (
    PortfolioOption,
    objective_for_state,
    select_portfolio,
)
from api.domain.room_quality import published_room_quality


@pytest.mark.parametrize('economy', [True, False])
@pytest.mark.parametrize('seed', range(40))
def test_random_search_and_delivery_agree_on_price_and_accepted_soft_needs(seed, economy):
    rng = random.Random(seed)
    priority = PreferenceValue(field='priority', value='price', strength='soft',
        source_message_id='economy', evidence_text='省钱优先')
    needs = state(*preferences(cooking='primary', bath='nice_to_have').values, *((priority,) if economy else ()))
    before = needs.model_dump_json()
    rows = [candidate(rng.choice(['SOFT_MATCH', 'SOFT_MISS']),
        rng.choice(['SOFT_MATCH', 'SOFT_MISS']), state=needs,
        price=rng.choice([1200, 1300, 1400, 1500])) for _ in range(8)]
    ranked = rank_search_result(needs, inventory(*rows)).listings
    options = [PortfolioOption(str(r.listing_id), r.monthly_rent_sgd, None,
        positive_features=frozenset(f.feature for f in published_room_quality(r).features if f.value is True),
        soft_compromise=nonbudget_losses(r.advisor_evaluation)) for r in ranked]
    selected = select_portfolio(options, objective_for_state(needs, count=1)).selected_ids[0]
    # Ties may use stable listing identity, but cannot disagree on cost/soft loss/quality.
    by_id = {o.key: o for o in options}
    first, winner = by_id[str(ranked[0].listing_id)], by_id[selected]
    assert (first.monthly_household_sgd, first.soft_compromise, first.positive_features) == (
        winner.monthly_household_sgd, winner.soft_compromise, winner.positive_features), f'seed={seed}'
    from api.services.candidate_pool import shortlist_rows
    tools = SimpleNamespace(state=needs, search_result=inventory(*ranked), observations={},
        decision=lambda row: row.candidate_assessment)
    shortlist = shortlist_rows(tools, limit=1)
    assert shortlist and shortlist[0].listing_id == ranked[0].listing_id
    rng.shuffle(rows)
    reshuffled = rank_search_result(needs, inventory(*rows)).listings
    assert [r.listing_id for r in reshuffled] == [r.listing_id for r in ranked]
    assert needs.model_dump_json() == before


@pytest.mark.parametrize('seed', range(100))
def test_random_portfolio_hard_fences_dominance_and_input_order(seed):
    rng = random.Random(seed)
    target = Decimal(rng.randrange(800, 2501, 100))
    objective = replace(objective_for_state(state(), count=rng.randint(1, 4)), budget_target=target,
        budget=target + 500, hard_reference_minutes=30, hard_private_bathroom=True)
    options = [PortfolioOption(str(i), Decimal(rng.randrange(600, 3201, 100)),
        rng.choice([None, 10, 20, 35]), compatible=rng.choice([True, True, False]),
        price_scope_verified=rng.choice([True, True, False]),
        private_bathroom=rng.choice([True, False, None]),
        positive_features=frozenset(rng.sample(['window', 'private_bathroom'], rng.randint(0, 2))))
        for i in range(20)]
    selected = select_portfolio(options, objective).selected_ids
    rng.shuffle(options)
    assert select_portfolio(options, objective).selected_ids == selected
    assert len(selected) <= objective.count
    for option in options:
        if option.key in selected:
            assert option.compatible and option.price_scope_verified and option.private_bathroom is True
            assert option.monthly_household_sgd <= objective.budget
            assert option.reference_minutes is not None and option.reference_minutes <= 30
    # With identical proof and benefits, an above-target price increase never helps.
    baseline = PortfolioOption('baseline', target, 20, private_bathroom=True)
    dearer = replace(baseline, key='dearer', monthly_household_sgd=target + rng.randint(1, 500))
    assert select_portfolio([dearer, baseline], replace(objective, count=1)).selected_ids == ('baseline',)
