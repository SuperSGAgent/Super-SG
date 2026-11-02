"""Resume a current discovery request, never an unresolved source component."""
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_original_source_selector_frame import case

from api.domain.rental_progressive import BoundTaskControlV2, bind_task_proposal_v2
from api.services.rental_task_lifecycle import reconcile_goal_scope

RECORDS = json.loads((Path(__file__).parent / 'fixtures/original_O28_contract_failures.json').read_text())['records']
ORIGINAL = next(row for row in RECORDS if row['case'].startswith('O1') and row['index'] == 3)


def setup(message=None, raw=None):
    tools, ids, _ = case()
    tools.message = ORIGINAL['message'] if message is None else message
    raw = deepcopy(ORIGINAL['proposals'][0]['task_context'] if raw is None else raw)
    return tools, ids, bind_task_proposal_v2(raw, message=tools.message)


def accept(tools, purpose, scope, **changes):
    state = tools.task_state
    owner = {key: getattr(state, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')}
    return state.accept_purpose(purpose, message=tools.message,
        owned_ids=tools.historical_listing_ids, owned_context={**owner, **changes}, source_scope_ids=scope)


def test_original_current_personal_resume_survives_unbound_comparison_without_source_authority():
    tools, _, bound = setup()
    original = bound.model_dump()
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert accepted.control == 'resume'
    assert accepted.control_quote == bound.control_quote and accepted.control_span == bound.control_span
    assert [g.kind for g in accepted.goals] == ['personal_comparison']
    assert not scope and tools.task_state.search_paused  # Reconciliation alone grants nothing.
    assert tools.task_state.unresolved_goal_obligations[0].goal == bound.goals[1]
    assert not tools.task_state.nodes and not tools.task_state.proposed_actions
    accepted_state = accept(tools, accepted, scope)
    assert not accepted_state.search_paused
    assert accepted_state.unresolved_goal_obligations == tools.task_state.unresolved_goal_obligations
    assert bound.model_dump() == original


@pytest.mark.parametrize('kind,quote', [('factual', '什么是押金？'), ('needs', '请保存我的条件')])
def test_factual_or_needs_component_cannot_independently_preserve_resume(kind, quote):
    message = f'现在恢复找房。{quote}。并比较不同房间的已写条件。'
    raw = deepcopy(ORIGINAL['proposals'][0]['task_context'])
    raw['goals'][0].update(kind=kind, quote=quote)
    tools, _, bound = setup(message, raw)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert accepted.control == 'unchanged' and accepted.control_quote is None and accepted.control_span is None
    assert accept(tools, accepted, scope).search_paused


def test_unbound_source_only_resume_stays_rejected():
    raw = deepcopy(ORIGINAL['proposals'][0]['task_context'])
    raw['goals'] = raw['goals'][1:]
    tools, _, bound = setup(raw=raw)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)
    assert tools.task_state.search_paused


def test_no_resume_is_not_minted_from_current_personal_goal():
    raw = deepcopy(ORIGINAL['proposals'][0]['task_context'])
    raw.update(control='unchanged')
    del raw['control_quote']
    tools, _, bound = setup(raw=raw)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert accepted.control == 'unchanged' and accept(tools, accepted, scope).search_paused


@pytest.mark.parametrize('wrapper', ['广告说：“{quote}”。', '假如{quote}。', '不要{quote}。'])
def test_noncurrent_personal_or_resume_proof_is_not_accepted(wrapper):
    quote = '现在恢复找房'
    message = wrapper.format(quote=quote) + '并比较不同房间的已写条件。'
    with pytest.raises(ValueError):
        setup(message)


@pytest.mark.parametrize('case_name', ['current_stop', 'prior_paused_extension', 'wrong_owner', 'rejected_personal'])
def test_normal_acceptance_fences_still_reject_resume(case_name):
    tools, _, bound = setup()
    if case_name == 'current_stop':
        tools.message = '先暂停搜索。' + tools.message
        # Original contradictory report is already rejected by the binder.
        with pytest.raises(ValueError):
            bind_task_proposal_v2(ORIGINAL['proposals'][0]['task_context'], message=tools.message)
        # Even a forged/prebound extension cannot revoke an accepted STOP.
        stop = BoundTaskControlV2(action='pause', quote='先暂停搜索', span=(0, len('先暂停搜索')))
        owner = {key: getattr(tools.task_state, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')}
        tools.task_state = tools.task_state.accept_control(stop, message=tools.message, owned_context=owner)
    elif case_name == 'prior_paused_extension':
        prior = bound.model_copy(update={'goals': bound.goals[:1], 'control': 'unchanged', 'control_quote': None, 'control_span': None})
        tools.task_state = accept(tools, prior, set())
    elif case_name == 'rejected_personal':
        # Even a forged already-bound value must fail ordinary acceptance.
        goal = bound.goals[0].model_copy(update={'quote': '不存在的当前请求'})
        bound = bound.model_copy(update={'goals': (goal, *bound.goals[1:])})
    with pytest.raises(ValueError):
        accepted, scope = reconcile_goal_scope(tools, bound)
        accept(tools, accepted, scope, **({'owner_id': 'foreign'} if case_name == 'wrong_owner' else {}))
    assert tools.task_state.search_paused and not tools.task_state.nodes


@pytest.mark.parametrize('bad_ids', [('hidden-source',), ('disclosed-first', 'foreign-source')])
def test_pending_bad_source_ids_never_become_read_scope(bad_ids):
    raw = deepcopy(ORIGINAL['proposals'][0]['task_context'])
    raw['goals'][1]['listing_ids'] = bad_ids
    tools, _, bound = setup(raw=raw)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert not scope and not any(g.listing_ids for g in accepted.goals)
    state = accept(tools, accepted, scope)
    assert not state.search_paused and state.unresolved_goal_obligations[0].goal.listing_ids == bad_ids
    assert not state.nodes and not state.proposed_actions


def test_other_protocol_does_not_receive_the_v2_control_exception():
    tools, _, bound = setup()
    tools.task_protocol = 'rental-task-context-v1'
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert accepted.control == 'unchanged' and not scope
    assert tools.task_state.search_paused
