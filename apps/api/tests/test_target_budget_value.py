from dataclasses import replace
from decimal import Decimal

from test_advisor_ranking import candidate, inventory

from api.domain.advisor_ranking import rank_search_result
from api.domain.budget_value import nonbudget_losses
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_portfolio_selection import (
    PortfolioOption,
    objective_for_state,
    select_portfolio,
)
from api.services.rental_soft_compromises import compromise_text


def state(*extra):
    return PreferenceState(values=(PreferenceValue(field='budget.target_monthly_sgd',
        value=1300, strength='soft', source_message_id='budget', evidence_text='1300左右'), *extra))


def test_search_promotes_evidenced_upgrade_but_not_equal_quality_price_increase():
    needs = state()
    baseline = candidate('SOFT_MATCH', 'SOFT_MISS', state=needs, price=1300)
    upgrade = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=1400)
    twin = candidate('SOFT_MATCH', 'SOFT_MISS', state=needs, price=1500)
    extravagant = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=3000)
    before = needs.model_dump_json()
    result = rank_search_result(needs, inventory(twin, extravagant, baseline, upgrade))
    assert [r.listing_id for r in result.listings] == [upgrade.listing_id, baseline.listing_id,
        twin.listing_id, extravagant.listing_id]
    assert needs.model_dump_json() == before
    assert result.listings[0].advisor_group == 'alternative'  # Disclose the genuine price tradeoff.


def test_1500_upgrade_leads_and_1300_reference_is_retained_within_requested_count():
    needs = state()
    cheap = PortfolioOption('reference', Decimal(1300), 20)
    better = replace(cheap, key='upgrade', monthly_household_sgd=Decimal(1500),
        positive_features=frozenset({'window', 'private_bathroom'}))
    twin = replace(better, key='expensive-twin', monthly_household_sgd=Decimal(1550))
    objective = objective_for_state(needs, count=2)
    selection = select_portfolio([cheap, twin, better], objective)
    assert selection.selected_ids == ('upgrade', 'reference')
    assert select_portfolio([cheap, twin, better], replace(objective, count=1)).selected_ids == ('upgrade',)
    assert Decimal(selection.audit()['budget_target']) == Decimal(1300)
    assert select_portfolio([cheap, replace(better, positive_features=frozenset())], objective).selected_ids[0] == 'reference'


def test_hard_ceiling_and_explicit_economy_override_upgrade_without_rewriting_target():
    cheap = PortfolioOption('reference', Decimal(1300), 20)
    better = replace(cheap, key='upgrade', monthly_household_sgd=Decimal(1500),
        positive_features=frozenset({'window', 'private_bathroom'}))
    ceiling = PreferenceValue(field='budget.max_monthly_sgd', value=1400, strength='hard',
        source_message_id='cap', evidence_text='最高1400')
    objective = objective_for_state(state(ceiling), count=2)
    result = select_portfolio([better, cheap], objective)
    assert result.selected_ids == ('reference',)
    assert ('upgrade', 'over_budget') in result.omissions
    priority = PreferenceValue(field='priority', value='price', strength='soft',
        source_message_id='economy', evidence_text='省钱优先')
    assert select_portfolio([better, cheap], objective_for_state(state(priority), count=1)).selected_ids == ('reference',)


def test_unqualified_upgrade_price_and_unknown_fit_cannot_win():
    needs = state()
    good = candidate('SOFT_MATCH', 'SOFT_MISS', state=needs, price=1300)
    unknown = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=1500, monthly=False)
    result = rank_search_result(needs, inventory(unknown, good))
    assert result.listings[0].listing_id == good.listing_id
    options = [PortfolioOption('known', Decimal(1300), 20),
        PortfolioOption('unknown', Decimal(1500), 10, price_scope_verified=False,
            positive_features=frozenset({'window', 'private_bathroom'}))]
    assert select_portfolio(options, objective_for_state(needs, count=2)).selected_ids == ('known',)


def test_premium_is_disclosed_without_claiming_budget_satisfaction_or_new_authority():
    needs = state()
    row = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=1500)
    text = compromise_text(row.candidate_assessment, state=needs)
    assert '1300' in text and '200' in text and '不是已获同意' in text
    assert '备选' not in text
    assert nonbudget_losses(row.candidate_assessment.candidate_evaluation) == (0, 0, 0)


def test_actual_source_bound_answer_discloses_upgrade_and_remains_replayable():
    from test_rental_advice_delivery import fixture

    from api.domain.preference_identity import state_identity
    from api.services.rental_advice_delivery import (
        is_canonical_source_advice,
        source_bound_advice,
    )
    needs = state(PreferenceValue(field='household.occupants', value=1, strength='hard',
        source_message_id='party', evidence_text='一个人住'))
    tools, row, decision = fixture(quote='普通房1500/月，限一人；有窗，独立卫生间。',
        offer_quote='普通房1500/月，限一人', amount=1500)
    assessed = candidate('SOFT_MATCH', 'SOFT_MATCH', state=needs, price=1500).candidate_assessment
    decision = decision.model_copy(update={'candidate_evaluation': assessed.candidate_evaluation})
    tools.state = tools.original = needs
    tools.search_identity = state_identity(needs)
    tools.decision = lambda _: decision
    before = needs.model_dump_json()
    answer = source_bound_advice(tools, listing_ids=(row.listing_id,))
    assert answer and '高于目标预算' in answer.reply and 'S$200' in answer.reply
    assert '租金符合你目前的人数和预算' not in answer.reply
    assert is_canonical_source_advice(answer, tools)
    assert needs.model_dump_json() == before
