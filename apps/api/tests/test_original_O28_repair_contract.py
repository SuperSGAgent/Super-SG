"""Original unseen-cohort failures remain ordinary provenance/state contracts."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_original_compositional_need_grammar import checked_changes, tools_for
from test_original_source_selector_frame import case
from test_task_purpose_v2_binding import proposal

from api.domain.rental_followthrough import pause_control_spans
from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_task_lifecycle import (
    canonical_source_scope,
    reconcile_goal_scope,
)

RECORDS = json.loads((Path(__file__).parent / 'fixtures/original_O28_contract_failures.json').read_text())['records']


def original(prefix, index):
    return next(row for row in RECORDS if row['case'].startswith(prefix) and row['index'] == index)


def test_original_selected_mother_daughter_people_and_budget_save_atomically():
    row = original('O2', 0)
    tools = tools_for(row['message'])
    checked = checked_changes(tools, row['proposals'][0]['changes'])
    assert not checked.rejected_targets, checked.issues
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {v.field.value: v.value for v in tools.state.values}
    assert values['household.occupants'] == 2
    assert values['budget.max_monthly_sgd'] == 2700


def test_original_current_composite_question_uses_proved_first_source_frame():
    row = original('O1', 1)
    tools, ids, _ = case()
    tools.message = row['message']
    raw = deepcopy(row['proposals'][1]['task_context'])
    raw['goals'][0]['listing_ids'] = [str(ids[0])]
    purpose = bind_task_proposal_v2(raw, message=tools.message)
    assert purpose.goals[0].span == (30, 61)
    accepted, allowed = reconcile_goal_scope(tools, purpose)
    assert allowed == {str(ids[0])}
    assert canonical_source_scope(tools, accepted) == allowed
    assert tools.task_state.search_paused and not tools.task_state.nodes


def test_original_only_source_explanation_search_ban_is_turn_local_not_global_pause():
    message = original('O2', 3)['message']
    assert not tuple(pause_control_spans(message))
    assert tuple(pause_control_spans('先暂停搜索。' + message))


@pytest.mark.parametrize('message', [
    '先只解释第一条广告，不要再搜索。',
    '只看刚才第一套房源，别再查房。',
    'Please only explain the first advertisement, do not search.',
])
def test_exclusive_source_response_keeps_search_ban_local(message):
    assert not tuple(pause_control_spans(message))


@pytest.mark.parametrize('message', [
    '先只解释第一条广告，暂停搜索。',
    '先只解释第一条广告，停止搜索。',
    'Please only explain the first advertisement, stop searching.',
    '解释第一条广告，不要再搜索。',
    '先只解释第一条广告。不要再搜索。',
    '广告写着“只解释第一条广告”。不要再搜索。',
    '朋友要求只解释第一条广告。不要再搜索。',
])
def test_source_context_does_not_remove_independent_durable_stop(message):
    assert tuple(pause_control_spans(message))


def test_ordinary_source_question_itself_stays_current_without_new_read_authority():
    row = original('O1', 1)
    raw = proposal(row['proposals'][1]['task_context']['goals'][0]['quote'], 'source_inspection')
    bound = bind_task_proposal_v2(raw, message=row['message'])
    assert bound.goals[0].span == (30, 61) and not bound.goals[0].listing_ids


@pytest.mark.parametrize('group', ['母女', '母子', '父女', '父子', '兄妹', '姐弟'])
@pytest.mark.parametrize('count', [2, 3])
def test_inclusive_group_apposition_does_not_supply_a_default_quantity(group, count):
    message = f'实际就是我们{group}{count}个人入住，同住一间卧室，不是租整套，也不是分别租床位。'
    tools = tools_for(message)
    checked = checked_changes(tools, {'occupants': count, 'evidence_clauses': {'occupants': 0}})
    assert not checked.rejected_targets, checked.issues
    tools.execute(checked.accepted_action, session=None, provider=None)
    assert next(v.value for v in tools.state.values if v.field.value == 'household.occupants') == count


@pytest.mark.parametrize('message', [
    '我们父母两个人入住。', '我们朋友两个人入住。', '我们公司两个人入住。',
    '朋友说：“实际就是我们母女两个人入住，不是租整套。”',
    '假如实际就是我们母女两个人入住，不是租整套。',
    '实际就是我们母女两个人入住，不过这只是朋友的情况。',
    '实际就是我们母女两个人入住，不是实际入住情况。',
])
def test_apposition_or_negative_property_cannot_rewrite_foreign_or_nonactual_people(message):
    checked = checked_changes(tools_for(message), {'occupants': 2, 'evidence_clauses': {'occupants': 0}})
    assert any(target.field == 'household.occupants' for target in checked.rejected_targets)
