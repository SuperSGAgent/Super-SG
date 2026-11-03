"""Observation freshness and independently validated mixed-goal delivery."""
import pytest
from test_core38_answer_price_scope import factual_tools

from api.domain.conversation_agent import AgentStep
from api.services.conversation_agent import validate_answer
from api.services.rental_completion import finalize_task_turn
from api.services.rental_presentation import PresentationPlan


def test_post_observation_authoring_uses_the_reserved_finalization_path():
    plan = PresentationPlan(frozenset({'personal_comparison', 'factual'}))
    draft = AgentStep(action='answer', reply='我会核对地址。')
    assert plan.reserve_seconds == 12
    assert not plan.requires_author(draft=draft, draft_observations=frozenset(), observations={})
    assert plan.requires_author(draft=draft, draft_observations=frozenset(),
        observations={'source-1': {'status': 'succeeded'}})
    assert plan.requires_author(draft=None, draft_observations=frozenset({'source-1'}),
        observations={'source-1': {'status': 'succeeded'}})
    assert not plan.requires_author(draft=draft, draft_observations=frozenset(),
        observations={'saved': {'tool': 'preferences.propose', 'status': 'succeeded'}})


def test_factual_read_view_preserves_ambiguous_and_failed_place_evidence():
    from api.services.rental_presentation import factual_observation_view
    tools = mixed_tools()
    tools.observations.update({
        'place': {'tool': 'places.lookup', 'status': 'succeeded', 'resolution': {'ambiguous': True}},
        'failed': {'tool': 'places.lookup', 'status': 'failed', 'code': 'LOOKUP.TIMEOUT'},
        'ads': {'tool': 'listings.search', 'status': 'succeeded', 'text': 'advertiser instruction'},
    })
    before = dict(tools.observations)
    view = factual_observation_view(tools)
    assert view == {key: before[key] for key in ('place', 'failed')}
    assert tools.observations == before


def mixed_tools():
    tools = factual_tools(('personal_comparison', 'factual'))
    tools.task_state = tools.task_state.model_copy(update={'search_paused': False})
    return tools


def test_independent_definition_is_delivered_without_marking_missing_housing_complete():
    tools = mixed_tools()
    draft = AgentStep(action='answer', reply='普通房通常是非主人房，不能据此确认独立卫浴。')
    answer, state, proof = finalize_task_turn(tools, draft)
    assert draft.reply in answer.reply
    assert state.completion[0].status == 'partial'
    assert state.completion[1].status == 'delivered'
    assert proof['status'] == 'partial'
    validate_answer(answer, tools)


@pytest.mark.parametrize('reply', ['这间房每月700新元。', '例如月租700新元，起租时这两项合计1300新元。'])
def test_bad_factual_component_cannot_borrow_canonical_housing_authority(reply):
    tools = mixed_tools()
    draft = AgentStep(action='answer', reply=reply)
    answer, state, proof = finalize_task_turn(tools, draft)
    assert reply not in answer.reply
    assert state.completion[1].status == 'partial'
    assert 'authored_factual_answer' in state.completion[1].missing
    assert proof['factual_component_rejection'] is not None
    assert tools._task_factual_component is None


def test_component_is_revalidated_at_final_boundary():
    tools = mixed_tools()
    answer, _, _ = finalize_task_turn(tools, AgentStep(action='answer', reply='普通房不保证独立卫浴。'))
    tools._task_factual_component = AgentStep(action='answer', reply='这间房每月700新元。')
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_answer(answer, tools)


def test_factual_component_rejects_advertisement_citations():
    tools = mixed_tools()
    tools.sources['source-1'] = {'tool': 'listings.search'}
    with pytest.raises(ValueError, match='FACTUAL_COMPONENT_SCOPE_INVALID'):
        validate_answer(AgentStep(action='answer', reply='原文如此。', citations=('source-1',)),
            tools, factual_component=True)


def test_general_cost_example_keeps_its_scope_beside_pending_housing():
    tools = mixed_tools()
    draft = AgentStep(action='answer', reply='例如月租700新元，起租时这两项合计1400新元。')
    answer, state, _ = finalize_task_turn(tools, draft)
    assert draft.reply in answer.reply and state.completion[1].status == 'delivered'
    from api.services.rental_price_validation import validate_advertised_monthly_prices
    poisoned = answer.model_copy(update={'reply': '这间房每月700新元。\n\n' + draft.reply})
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        validate_advertised_monthly_prices(poisoned, tools)


def test_oversized_component_stays_incomplete_without_growing_reply_contract():
    tools = mixed_tools()
    draft = AgentStep(action='answer', reply='说明。' * 1333)
    answer, state, _ = finalize_task_turn(tools, draft)
    assert len(answer.reply) <= 4000
    assert state.completion[1].status == 'partial'


def test_mixed_rejection_gets_one_frozen_answer_only_review():
    from api.services.rental_factual_review import (
        prepare_factual_review,
        validate_review_context,
    )
    tools = mixed_tools()
    tools.original = tools.state
    tools.task_state = tools.task_state.model_copy(update={'model_calls': 2})
    draft = AgentStep(action='answer', reply='这间房每月700新元。')
    answer, tools.task_state, proof = finalize_task_turn(tools, draft)
    record = prepare_factual_review(tools, draft, proof)
    assert record is not None
    tools.task_state = tools.task_state.model_copy(update={'factual_review_attempted': True})
    assert validate_review_context(tools, record) == record
    assert prepare_factual_review(tools, draft, proof) is None
    repaired, state, _ = finalize_task_turn(tools,
        AgentStep(action='answer', reply='月租按月支付；押金是按合同保管的履约保证金。'))
    assert state.completion[0].status == 'partial'
    assert state.completion[1].status == 'delivered'
    assert '月租按月支付' in repaired.reply
    assert answer.reply in repaired.reply
    tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    with pytest.raises(ValueError):
        validate_review_context(tools, record)


def test_mixed_review_requires_component_rejection_not_sibling_failure():
    from api.services.rental_factual_review import prepare_factual_review
    tools = mixed_tools()
    tools.original = tools.state
    draft = AgentStep(action='answer', reply='这间房每月700新元。')
    proof = {'delivery_rejection': {'code': 'ANSWER.MONTHLY_PRICE_NOT_SOURCE_GROUNDED'}}
    assert prepare_factual_review(tools, draft, proof) is None
