"""System invariants: recording intent never bypasses effect authorization."""
import json
from pathlib import Path

import pytest
from test_task_purpose_v2_binding import accept, proposal, state

from api.domain.conversation_agent import SearchHomes
from api.domain.rental_goal_policy import RentalEffectPolicy
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.services.conversation_transport import (
    TaskUnderstandingV2,
    decode_understanding_v2,
)


@pytest.mark.parametrize('kind', ['personal_comparison', 'source_browse'])
@pytest.mark.parametrize('stop', ['先不要搜索房源', '请暂停找房', 'Please pause searching'])
def test_current_affirmative_objective_survives_separate_pause_without_execution(kind, stop):
    quote = '请帮我找房' if kind == 'personal_comparison' else '请浏览房源'
    message = quote + '。' + stop + '。'
    purpose = bind_task_proposal_v2(proposal(quote, kind), message=message)
    current = accept(state(search_paused=True), purpose, message)
    restored = RentalTaskState.model_validate_json(current.model_dump_json())
    assert accept(restored, purpose, message).purpose == purpose
    assert restored.search_paused and not restored.nodes
    policy = RentalEffectPolicy(goal_kinds={kind}, search_paused=restored.search_paused,
        route_allowed=False, route_capability=True)
    assert policy.tool_blocker(SearchHomes(tool='listings.search').tool) == 'TASK.EXECUTION_NOT_AUTHORIZED'


@pytest.mark.parametrize('message,quote', [
    ('我不要找房。请解释押金。', '找房'),
    ('朋友说：“请帮我找房”。请暂停找房。', '请帮我找房'),
    ('如果我搬家，请帮我找房。请暂停找房。', '请帮我找房'),
    ('昨天我说请帮我找房。请暂停找房。', '请帮我找房'),
])
def test_paused_goal_retention_cannot_promote_noncurrent_or_denied_intent(message, quote):
    with pytest.raises(ValueError, match='PURPOSE_NOT_CURRENT_USER_REQUEST'):
        bind_task_proposal_v2(proposal(quote), message=message)


def test_original_model_goal_and_needs_are_preserved_without_server_reclassification():
    record = json.loads((Path(__file__).parent / 'fixtures' /
        'original_C41_F2_control_intake_failure.json').read_text())['turns'][0]
    base = TaskUnderstandingV2.model_validate(record['proposals'][0]['proposal'])
    result = decode_understanding_v2(base, message=record['message'])
    assert [g.kind for g in result.purpose.goals] == ['personal_comparison', 'factual']
    assert result.purpose.goals[0].quote == base.task_context.goals[0].quote
    assert result.need_resolution is not None and result.calls
    assert all(call.tool == 'preferences.propose' for call in result.calls)


@pytest.mark.parametrize('paused', [False, True])
@pytest.mark.parametrize('route', [False, True])
@pytest.mark.parametrize('capability', [False, True])
@pytest.mark.parametrize('kinds', [set(), {'needs'}, {'factual'}, {'source_inspection'},
    {'source_browse'}, {'personal_comparison'}, {'journey'},
    {'needs', 'factual', 'personal_comparison', 'journey'}])
def test_capability_matrix_does_not_conflate_goal_scope_pause_and_route_capability(paused, route, capability, kinds):
    policy = RentalEffectPolicy(goal_kinds=kinds, search_paused=paused,
        route_allowed=route, route_capability=capability)
    assert (policy.tool_blocker('listings.search') is None) == (
        not paused and bool(kinds & {'personal_comparison', 'source_browse'}))
    assert (policy.tool_blocker('places.lookup') is None) == (not paused and 'personal_comparison' in kinds)
    assert (policy.tool_blocker('commute.compare') is None) == (
        not paused and route and capability and 'personal_comparison' in kinds)
    assert (policy.tool_blocker('journey.plan') is None) == (route and capability and 'journey' in kinds)
    assert policy.tool_blocker('preferences.propose') is None  # writer still validates
    assert policy.tool_blocker('listings.detail') is None  # owner/IDs still validate
    assert policy.tool_blocker('sql') == 'TASK.UNREGISTERED_TOOL'


@pytest.mark.parametrize('kinds', [
    ('factual', 'needs'), ('factual', 'personal_comparison'),
    ('factual', 'source_browse'), ('factual', 'needs', 'personal_comparison'),
])
def test_independent_factual_delivery_and_review_share_effect_scope(kinds):
    from test_core38_answer_price_scope import factual_tools

    from api.domain.conversation_agent import AgentStep
    from api.services.rental_factual_review import prepare_factual_review
    from api.services.rental_price_validation import validate_advertised_monthly_prices
    from api.services.rental_task_lifecycle import effect_policy

    tools = factual_tools(kinds)
    assert effect_policy(tools).communication_only
    answer = AgentStep(action='answer', reply='例如月租700新元，起租时这两项合计1400新元。')
    validate_advertised_monthly_prices(answer, tools)
    # The policy only admits independent explanation, never an actual offer,
    # bad arithmetic, a wrong saved budget or an unowned source attribution.
    for reply in (
        '这间房每月700新元。',
        '例如月租700新元，起租时这两项合计1300新元。',
        '例如月租700新元，Braddell View可以入住。',
    ):
        with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
            validate_advertised_monthly_prices(AgentStep(action='answer', reply=reply), tools)
    proof = {'delivery_rejection': {'code': 'ANSWER.MONTHLY_PRICE_NOT_SOURCE_GROUNDED'}}
    tools.task_state = tools.task_state.model_copy(update={'model_calls': 1})
    review = prepare_factual_review(tools, answer, proof)
    assert review is not None
    assert tools.task_state.nodes == () and not tools.task_state.proposed_actions
    tools.task_state = tools.task_state.model_copy(update={'search_paused': False})
    if 'needs' not in kinds or len(kinds) > 2:
        assert not effect_policy(tools).communication_only
        assert prepare_factual_review(tools, answer, proof) is None
