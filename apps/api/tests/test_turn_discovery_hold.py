"""Turn-local restrictions share effect admission without mutating durable intent."""
import pytest
from test_core38_answer_price_scope import factual_tools

from api.domain.rental_followthrough import (
    current_turn_discovery_hold,
    pause_control_spans,
)
from api.services.rental_task_lifecycle import effect_policy


@pytest.mark.parametrize('message', [
    '这一轮不要搜索房源，也不要计算路线。',
    '本轮不要搜索房源。',
    '这轮不要找房。',
    '请先核实公共参考点，这次不要搜索房源。',
    '本轮只解释押金，不要搜索房源。',
])
def test_turn_hold_blocks_actual_effects_without_persisting_pause(message):
    assert current_turn_discovery_hold(message)
    assert not tuple(pause_control_spans(message))
    tools = factual_tools(('personal_comparison', 'factual'))
    tools.task_state = tools.task_state.model_copy(update={'search_paused': False})
    tools.message = message
    assert effect_policy(tools).tool_blocker('listings.search')
    assert effect_policy(tools).tool_blocker('commute.compare')
    assert not tools.task_state.search_paused
    tools.message = '请继续找房。'
    assert effect_policy(tools).tool_blocker('listings.search') is None
    tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    assert effect_policy(tools).tool_blocker('listings.search')


@pytest.mark.parametrize('message', [
    '朋友说这一轮不要搜索房源。', '如果这一轮不要搜索房源会怎样？',
    '广告写着“这一轮不要搜索房源”。', '例如这一轮不要搜索房源。',
    '昨天我说这一轮不要搜索房源。', '这一轮请搜索房源。',
    '暂停找房。', '找房继续暂停。',
])
def test_noncurrent_scopes_cannot_supply_turn_hold(message):
    assert not current_turn_discovery_hold(message)


def test_postposed_continuing_pause_is_durable():
    assert tuple(pause_control_spans('这不是修改实际预算，找房继续暂停。'))


def test_arithmetic_presentation_contract_passes_existing_validator():
    from api.domain.conversation_agent import AgentStep
    from api.services.rental_price_validation import validate_advertised_monthly_prices
    tools = factual_tools(('factual',))
    validate_advertised_monthly_prices(AgentStep(action='answer',
        reply='例如月租900新元，押金与首月租金合计1800新元。'), tools)
