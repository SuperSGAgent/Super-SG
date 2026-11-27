"""Normal and generation-failure projections select the same current proof pool."""
import itertools
from copy import deepcopy

import pytest
from test_rental_advice_delivery import fixture, preference

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceField as F
from api.services.rental_advice_delivery import (
    is_canonical_source_advice,
    source_advice_projection,
    source_bound_advice,
    source_bound_advice_subset,
)


def portfolio_fixture():
    variants = []
    for index, (amount, minutes) in enumerate([(1300, 22), (980, 40), (600, 61)]):
        quote = f'小房{amount}/月，限一人；有窗户。'
        tools, row, decision = fixture(quote=quote, offer_quote=f'小房{amount}/月，限一人', amount=amount)
        row = row.model_copy(update={'address': f'District {index}', 'title': f'Independent room {index}'})
        variants.append((tools, row, decision, minutes))
    tools = variants[0][0]
    common_time = tools.observations['route']['route']['travel_at']
    tools.sources, tools.observations, tools.source_listing_ids = {}, {}, {}
    for index, (other, row, _, minutes) in enumerate(variants):
        # The first variant shares tools, so reconstruct its source from a fresh
        # fixture before binding the same independently generated row identity.
        source = {'tool': 'listings.search', 'status': 'succeeded', 'catalog_revision': 'catalog-current',
            'binding': {'task_id': str(tools.task_id)},
            'listings': [{'listing_id': str(row.listing_id), 'observation_id': str(row.observation_id)}]}
        template = other.observations.get('route') if other is not tools else None
        if template is None:
            template = variants[1][0].observations['route']
        route = deepcopy(template)
        route['binding'].update(task_id=str(tools.task_id), listing_id=str(row.listing_id), observation_id=str(row.observation_id))
        route['listing'] = {'listing_id': str(row.listing_id), 'observation_id': str(row.observation_id)}
        route['route']['travel_at'] = common_time
        route['route']['itineraries'][0]['total_seconds'] = minutes * 60
        route['destination_reference'] = {'label': 'NUS reference', 'address': 'One current owned reference'}
        for name, item in [(f'ads-{index}', source), (f'route-{index}', route)]:
            tools.sources[name] = {'tool': item['tool']}
            tools.observations[name] = item
            tools.source_listing_ids[name] = {row.listing_id}
    rows = tuple(value[1] for value in variants)
    decisions = {row.listing_id: decision for _, row, decision, _ in variants}
    tools.decision = lambda row: decisions[row.listing_id]
    tools.search_result = tools.search_result.model_copy(update={'listings': rows, 'total': 3})
    tools.observed_listing_ids = set(decisions)
    tools.message = '请先比较两套房源的房间条件和公共交通，不要多于两套。'
    tools.automatic_choice_scope = True
    tools.eligibility_answers = ()
    return tools, rows


def test_full_measured_pool_precedes_bound_for_normal_and_timeout_projection():
    tools, rows = portfolio_fixture()
    before = deepcopy(tools.observations)
    expected = (rows[0].listing_id, rows[1].listing_id)
    for permutation in itertools.permutations(rows):
        tools.search_result = tools.search_result.model_copy(update={'listings': permutation})
        normal = source_bound_advice(tools, listing_ids=(rows[0].listing_id, rows[2].listing_id))
        recovered, omitted = source_bound_advice_subset(tools, listing_ids=tuple(row.listing_id for row in permutation))
        assert normal.listing_ids == recovered.listing_ids == expected
        assert normal.reply == recovered.reply and is_canonical_source_advice(normal, tools)
        assert omitted == (rows[2].listing_id,)
        projection = source_advice_projection(tools, listing_ids=normal.listing_ids)
        decision = projection.selection_decision
        assert set(decision.considered_ids) == {str(row.listing_id) for row in rows}
        assert not decision.quality_tradeoff_ids  # same window evidence is not a unique upgrade
        assert decision.audit()['selected_ids'] == [str(key) for key in expected]
    assert tools.observations == before


def test_explicit_economy_reverses_objective_but_not_source_or_price_scope():
    tools, rows = portfolio_fixture()
    tools.state = tools.state.model_copy(update={'values': tools.state.values + (preference(F.PRIORITY, 'price'),)})
    tools.search_identity = state_identity(tools.state)
    for observation in tools.observations.values():
        if observation['tool'] == 'commute.check':
            observation['preference_identity'] = tools.search_identity
    answer = source_bound_advice(tools, listing_ids=tuple(row.listing_id for row in rows))
    assert answer.listing_ids == (rows[2].listing_id, rows[1].listing_id)
    assert is_canonical_source_advice(answer, tools)
    from api.commute.answer_validation import validate_travel_answer
    assert '参考行程比第1套短' in answer.reply
    validate_travel_answer(answer, tools, identity=tools.search_identity)


@pytest.mark.parametrize('mutation', ['foreign_task', 'expired', 'other_revision', 'unobserved'])
def test_fenced_measurement_cannot_participate_in_automatic_selection(mutation):
    tools, rows = portfolio_fixture()
    route = tools.observations['route-1']
    if mutation == 'foreign_task':
        route['binding']['task_id'] = 'foreign-owner-task'
    elif mutation == 'expired':
        route['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    elif mutation == 'other_revision':
        route['binding']['preference_revision'] += 1
    else:
        tools.observed_listing_ids.remove(rows[1].listing_id)
    answer = source_bound_advice(tools, listing_ids=tuple(row.listing_id for row in rows))
    assert answer and rows[1].listing_id not in answer.listing_ids
    assert answer.listing_ids == (rows[0].listing_id, rows[2].listing_id)
    assert all(ref.source != 'route-1' for ref in answer.travel_references)


def test_priority_diagnostic_uses_same_destination_objective_without_inventing_primary_preference():
    from api.domain.conversation_agent import AgentStep
    from api.services.candidate_pool import unaddressed_priority_tradeoffs
    from api.services.rental_decision_rationale import objective_explanation
    tools, rows = portfolio_fixture()
    assert not any(value.field == F.PRIORITY for value in tools.state.values)
    wrong = AgentStep(action='answer', reply='已有比较', listing_ids=(rows[0].listing_id, rows[2].listing_id))
    assert unaddressed_priority_tradeoffs(wrong, tools) == (str(rows[1].listing_id),)
    correct = source_bound_advice(tools, listing_ids=wrong.listing_ids)
    assert not unaddressed_priority_tradeoffs(correct, tools)
    explanation = objective_explanation(tools.state)
    assert '最重要' not in explanation and '最在意' not in explanation
    assert '参考行程' in explanation and '租金' in explanation
    tools.state = tools.state.model_copy(update={'values': tools.state.values + (preference(F.PRIORITY, 'price'),)})
    assert not unaddressed_priority_tradeoffs(wrong, tools)


def test_alternative_discloses_actual_price_difference_and_preserves_canonical_replay():
    tools, rows = portfolio_fixture()
    answer = source_bound_advice(tools, listing_ids=(rows[0].listing_id, rows[1].listing_id))
    assert '省钱选择' in answer.reply and '低S$320' in answer.reply
    assert '额外费用仍按各房源核对' in answer.reply
    assert '少约' not in answer.reply  # The cheaper room has a longer reference trip.
    assert is_canonical_source_advice(answer, tools)


def test_one_initial_draft_does_not_limit_an_automatic_whole_pool_comparison():
    tools, rows = portfolio_fixture()
    tools.message = '请帮我比较合适的房源。'
    answer = source_bound_advice(tools, listing_ids=(rows[0].listing_id,))
    assert answer and len(answer.listing_ids) == 3
    assert set(answer.listing_ids) == {r.listing_id for r in rows}
    assert is_canonical_source_advice(answer, tools)
    tools.message = '只推荐一套房源。'
    bounded = source_bound_advice(tools, listing_ids=(rows[0].listing_id,))
    assert bounded and len(bounded.listing_ids) == 1
