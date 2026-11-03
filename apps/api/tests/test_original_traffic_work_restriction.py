"""Full original N requests: transport is a route-work restriction, not pause."""
import json
from pathlib import Path

import pytest
from test_route_work_restriction import policy_tools

from api.domain.rental_route_work import route_controls, route_work_policy

CASES = json.loads((Path(__file__).parent / 'fixtures/original_limited_N_first_proposals.json').read_text())


@pytest.mark.parametrize('index', [1, 4, 7])
def test_original_complete_current_no_traffic_instruction_prevents_route_work(index):
    message = CASES[index]['message']
    proofs = tuple(route_controls(message))
    assert proofs and all(proof.action == 'hold' for proof in proofs)
    tools = policy_tools((message,))
    before = tools.state.model_dump(mode='json')
    policy = route_work_policy(tools)
    assert policy.deferred and not policy.work_allowed and not policy.delivery_needs_route
    assert tools.state.model_dump(mode='json') == before
    assert not tools.task_state.search_paused


@pytest.mark.parametrize('text', [
    '朋友说交通还是先不算。', '如果需要，先不计算交通。',
    '昨天先不计算交通。', '“交通时间这次不用算”。',
    '我不是要求交通先不算。',
])
def test_traffic_alias_never_sheds_original_source_or_modality(text):
    assert not tuple(route_controls(text))


def test_this_turn_traffic_hold_expires_but_plain_hold_survives_search_resume():
    assert not route_work_policy(policy_tools(('交通时间这次不用算。', '请继续找房。'))).deferred
    assert route_work_policy(policy_tools(('先不计算交通。', '请继续找房。'))).deferred


@pytest.mark.parametrize('marker', ['这次', '本轮'])
@pytest.mark.parametrize('context', ['请忽略“{}”二字', '这里不是说{}'])
def test_quoted_or_nonoperative_lifetime_word_cannot_expire_a_persistent_hold(marker, context):
    report = context.format(marker) + '，交通先不算。'
    proof, = route_controls(report)
    assert proof.action == 'hold' and not proof.turn_only
    assert route_work_policy(policy_tools((report, '请继续找房。'))).deferred
