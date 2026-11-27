"""Acceptance of shared decision policy, not phrase-by-phrase dialogue routing."""
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_advisor_ranking import candidate, inventory
from test_candidate_refinement import setup
from test_target_budget_value import state

from api.domain.advisor_ranking import rank_search_result
from api.domain.budget_value import ignored_value_features
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceAcknowledgement, PreferenceValue
from api.domain.rental_portfolio_selection import (
    PortfolioOption,
    objective_for_state,
    select_portfolio,
)
from api.services.candidate_pool import shortlist_rows
from api.services.rental_refinement import refinement_question


def test_source_mentions_are_not_a_reason_to_block_comparison(monkeypatch):
    tools, rows, decisions = setup(monkeypatch)
    rows = [row.model_copy(update={'description': '有独卫，可以做饭，屋主同住，水电包含。',
        'private_bathroom': None, 'utilities_included': None,
        'cooking_allowed': None, 'landlord_resident': None, 'field_statuses': {}}) for row in rows]
    # The original source still exists, but these are not verified two-sided facts.
    assert refinement_question(tools, rows, decisions) is None


def test_known_versus_unknown_is_not_known_versus_absent(monkeypatch):
    tools, rows, decisions = setup(monkeypatch)
    rows = [r.model_copy(update={'field_statuses': {'private_bathroom': FieldStatus.PRESENT}
        if i == 0 else {}, 'private_bathroom': True if i == 0 else None, 'utilities_included': None})
        for i, r in enumerate(rows)]
    assert refinement_question(tools, rows, decisions) is None


def test_verified_tradeoff_still_prompts_and_unknowns_do_not_vote(monkeypatch):
    tools, rows, decisions = setup(monkeypatch)
    # Two known bathroom groups beat utilities mentioned in just one source.
    rows = [r.model_copy(update={'field_statuses': {'private_bathroom': FieldStatus.PRESENT},
        'description': '普通房，水电包含。'}) for r in rows]
    q = refinement_question(tools, rows, decisions)
    assert q.target_fields == ('private_bathroom.required',)
    assert '更倾向' in q.text and '这项不限' in q.text
    assert '必须有独立卫生间，还是' not in q.text


@pytest.mark.parametrize('choice', ['false', 'flexible', 'soft_positive', 'declined'])
@pytest.mark.parametrize('premium', [50, 75, 100, 125])
def test_feature_value_follows_user_across_search_shortlist_and_portfolio(choice, premium):
    needs = state()
    if choice in ('false', 'soft_positive'):
        needs.values += (PreferenceValue(field='private_bathroom.required',
            value=choice == 'soft_positive', strength='soft', source_message_id='u',
            evidence_text='独卫不是要求' if choice == 'false' else '希望独卫'),)
    else:
        needs.consultation.acknowledgements = (PreferenceAcknowledgement(
            field='private_bathroom.required', status=choice, source_message_id='u', evidence_text='独卫不限'),)
    before = needs.model_dump_json()
    cheap = candidate('SOFT_MATCH', 'SOFT_MISS', state=needs, price=1300)
    bath = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=1300 + premium)
    ranked = rank_search_result(needs, inventory(bath, cheap))
    expected = cheap if choice in ('false', 'flexible') else bath
    assert ranked.listings[0].listing_id == expected.listing_id
    tools = SimpleNamespace(state=needs, search_result=ranked, observations={},
        decision=lambda row: row.candidate_assessment)
    assert shortlist_rows(tools, limit=1)[0].listing_id == expected.listing_id
    baseline = PortfolioOption('cheap', Decimal(1300), None)
    upgrade = replace(baseline, key='bath', monthly_household_sgd=Decimal(1300 + premium),
        positive_features=frozenset({'private_bathroom'}))
    result = select_portfolio([upgrade, baseline], objective_for_state(needs, count=1))
    assert result.selected_ids == (('cheap',) if choice in ('false', 'flexible') else ('bath',))
    assert needs.model_dump_json() == before
    assert bath.private_bathroom is True  # Valuation is not deletion of a fact.


def test_flexibility_does_not_erase_unrelated_benefits():
    needs = state(PreferenceValue(field='private_bathroom.required', value=False,
        strength='soft', source_message_id='u', evidence_text='独卫不要求'))
    assert ignored_value_features(needs) == frozenset({'private_bathroom'})
    baseline = PortfolioOption('cheap', Decimal(1300), None)
    window = replace(baseline, key='window', monthly_household_sgd=Decimal(1400),
        positive_features=frozenset({'window', 'private_bathroom'}))
    assert select_portfolio([baseline, window], objective_for_state(needs, count=1)).selected_ids == ('window',)


def test_target_budget_portfolio_exposes_different_advantages_not_three_similar_rooms():
    from itertools import permutations

    from api.domain.rental_portfolio_selection import relative_advantages
    objective = objective_for_state(state(), count=3)
    lead = PortfolioOption('lead', Decimal(1300), 25, reference_scenario='same-trip',
        positive_features=frozenset({'window', 'private_bathroom'}))
    twin = replace(lead, key='twin', monthly_household_sgd=Decimal(1320))
    cheap = replace(lead, key='cheaper', monthly_household_sgd=Decimal(1100),
        reference_minutes=30, positive_features=frozenset({'window'}))
    fast = replace(lead, key='faster', monthly_household_sgd=Decimal(1400),
        reference_minutes=15, positive_features=frozenset({'window'}))
    for rows in permutations((lead, twin, cheap, fast)):
        assert select_portfolio(rows, objective).selected_ids == ('lead', 'cheaper', 'faster')
    saving = relative_advantages(lead, cheap, objective)
    assert saving.monthly_saving_sgd == 200 and saving.reference_minutes_saved is None
    journey = relative_advantages(lead, fast, objective)
    assert journey.reference_minutes_saved == 10 and journey.monthly_saving_sgd is None
    assert relative_advantages(lead, replace(fast, reference_scenario='different-trip'), objective).reference_minutes_saved is None
    assert relative_advantages(lead, replace(cheap, price_scope_verified=False), objective).monthly_saving_sgd is None


def test_distinct_alternatives_cannot_override_explicit_priority_or_hard_limits():
    objective = replace(objective_for_state(state(), count=2), budget=Decimal(1300), hard_reference_minutes=30)
    base = PortfolioOption('base', Decimal(1300), 20, reference_scenario='same-trip',
        positive_features=frozenset({'window', 'private_bathroom'}))
    far = replace(base, key='far', monthly_household_sgd=Decimal(800), reference_minutes=45)
    expensive = replace(base, key='expensive', monthly_household_sgd=Decimal(1500), reference_minutes=10)
    assert select_portfolio([base, far, expensive], objective).selected_ids == ('base',)
    low = replace(base, key='low', monthly_household_sgd=Decimal(1000))
    assert select_portfolio([base, low], replace(objective, priority='price', explicit_priority=True)).selected_ids == ('low', 'base')


def test_unmeasured_locality_hint_cannot_hold_compatible_candidates_hostage():
    from test_feedback_refinement_loop import decision

    from api.domain.preferences import PreferenceState
    from api.domain.rental_progressive import progressive_plan
    pending = decision('不可煮，不允许宠物，不允许访客')
    ready = decision('普通房1000/月，仅限一人。')
    # Keep source evidence separate from current hypothetical qualification.
    ready = ready.model_copy(update={'eligibility': 'eligible', 'conditions': ()})
    plan = progressive_plan([pending, ready], PreferenceState(), preferred_ids=(pending.listing_id,))
    assert plan.action == 'compare_eligible' and plan.question is None
    assert ready.listing_id in plan.eligible_ids and pending.listing_id not in plan.eligible_ids
    excluded = ready.model_copy(update={'eligibility': 'excluded'})
    next_plan = progressive_plan([pending, excluded], PreferenceState(), preferred_ids=(pending.listing_id,))
    assert next_plan.action == 'ask_user'  # Restriction matters once no compatible option remains.
