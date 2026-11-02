"""A server readiness gap requests a typed proposal, never infers its value."""
from copy import deepcopy
from dataclasses import replace

import pytest
from pydantic import ValidationError
from test_task_correction_contract import binding, pending, setup

from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.rental_task_correction import (
    TaskCorrectionError,
    correction_packet_metadata,
    merge_task_correction,
    prepare_required_budget_argument,
)

MESSAGE = '请找两个房间，一个人住，在NUS上学，预算每月1900。'


def fixture(message=MESSAGE):
    tools, base = setup(message, changes={'occupants': 1, 'school': 'NUS'}, trip=False)
    _, resolution, obligation, purpose = pending(tools, base)
    tools.task_state = tools.task_state.model_copy(update={'purpose': purpose, 'update_obligation': obligation})
    return tools, base, resolution


def prepare(tools, base, resolution):
    return prepare_required_budget_argument(base, message=tools.message,
        binding=binding(tools, tools.task_state.purpose), preference_state=tools.state,
        actor_context=tools.current_renter_actor_binding()['actor_context'],
        actual_resolution=resolution, accepted_task=tools.task_state.purpose,
        task_state=tools.task_state, allow_commute=True)


def merge(tools, prepared, value):
    return merge_task_correction(prepared, value, message=tools.message,
        current_binding=binding(tools, tools.task_state.purpose), preference_state=tools.state,
        actor_context=tools.current_renter_actor_binding()['actor_context'],
        preflight_resolution=tools.validated_requirement_resolution, task_state=tools.task_state)


def test_missing_argument_is_not_declared_rejected_edit_and_never_writes_without_model():
    tools, base, resolution = fixture()
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    prepared = prepare(tools, base, resolution)
    assert prepared is not None
    assert prepared.pending_execution_targets == () and not resolution.rejected_targets
    assert set(prepared.wire_model.model_fields) == {'changes'}
    assert prepared.permitted_arguments == ('budget_ceiling_sgd',)
    assert correction_packet_metadata(prepared)['not_a_rejected_user_update']
    assert (tools.state, tools.patch, tools.task_state) == before
    result = merge(tools, prepared, {'changes': {'budget_ceiling_sgd': 1900}})
    assert (tools.state, tools.patch, tools.task_state) == before
    assert [op.f.value for op in result.execution_resolution.accepted_action.operations] == ['budget.max_monthly_sgd']
    assert result.merged_understanding.task_context == base.task_context
    tools.execute(result.execution_resolution.accepted_action)
    assert sum(op.field.value == 'household.occupants' for op in tools.patch.operations) == 1
    assert sum(op.field.value == 'budget.max_monthly_sgd' for op in tools.patch.operations) == 1


def test_unknown_budget_can_remain_missing_and_model_cannot_invent_numeric_value():
    tools, base, resolution = fixture('请找两个房间，一个人住，在NUS上学，预算暂未决定。')
    prepared = prepare(tools, base, resolution)
    result = merge(tools, prepared, {'changes': {}})
    assert result.execution_resolution.accepted_action is None
    with pytest.raises(TaskCorrectionError, match='REQUIRED_ARGUMENT_NOT_PROVEN'):
        merge(tools, prepared, {'changes': {'budget_ceiling_sgd': 1900}})
    assert all(value.field.value != 'budget.max_monthly_sgd' for value in tools.state.values)


@pytest.mark.parametrize('value', [
    {'changes': {'occupants': 2}}, {'task_context': {}},
    {'changes': {'budget_ceiling_sgd': None}},
    {'changes': {'budget_ceiling_sgd': 1900, 'clear_fields': ['occupants']}},
    {'changes': {'budget_ceiling_sgd': 1900, 'evidence_clauses': {'occupants': 0}}},
])
def test_required_argument_wire_cannot_replan_or_change_siblings(value):
    tools, base, resolution = fixture()
    prepared = prepare(tools, base, resolution)
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    with pytest.raises((ValidationError, ValueError)):
        merge(tools, prepared, value)
    assert (tools.state, tools.patch, tools.task_state) == before


def test_search_pause_or_nonpersonal_goal_never_opens_required_argument():
    tools, base, resolution = fixture()
    tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    assert prepare(tools, base, resolution) is None
    tools.task_state = tools.task_state.model_copy(update={'search_paused': False})
    raw = base.task_context.model_dump(mode='json')
    raw['goals'][0] = {key: raw['goals'][0][key] for key in ('kind', 'actor', 'modality', 'quote')}
    raw['goals'][0]['kind'] = 'needs'
    base = base.model_copy(update={'task_context': type(base.task_context).model_validate(raw)})
    tools.task_state = tools.task_state.model_copy(update={'purpose': bind_task_proposal_v2(base.task_context, message=tools.message)})
    assert prepare(tools, base, resolution) is None


def test_stale_control_obligation_or_owner_cannot_merge():
    tools, base, resolution = fixture()
    prepared = prepare(tools, base, resolution)
    tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    with pytest.raises(TaskCorrectionError, match='STALE_BINDING'):
        merge(tools, prepared, {'changes': {'budget_ceiling_sgd': 1900}})
    with pytest.raises(TaskCorrectionError, match='STALE_BINDING'):
        merge_task_correction(prepared, {'changes': {'budget_ceiling_sgd': 1900}},
            message=tools.message, current_binding=replace(prepared.binding, owner_id='foreign'),
            preference_state=tools.state, actor_context=tools.current_renter_actor_binding()['actor_context'],
            preflight_resolution=tools.validated_requirement_resolution, task_state=tools.task_state)


@pytest.mark.parametrize('update', [
    {'model_inflight': True}, {'model_token_reservation': 800},
    {'owner_id': 'foreign'}, {'message_id': 'old'}, {'epoch': 99},
])
def test_merge_rechecks_complete_server_state_not_just_model_binding(update):
    tools, base, resolution = fixture()
    prepared = prepare(tools, base, resolution)
    actor = tools.current_renter_actor_binding()['actor_context']
    tools.task_state = tools.task_state.model_copy(update=update)
    with pytest.raises(TaskCorrectionError):
        merge_task_correction(prepared, {'changes': {'budget_ceiling_sgd': 1900}},
            message=tools.message, current_binding=prepared.binding, preference_state=tools.state,
            actor_context=actor, preflight_resolution=tools.validated_requirement_resolution,
            task_state=tools.task_state)


def test_exact_factory_checkpoint_roundtrip_and_once_only_preparation():
    from api.services import rental_task_lifecycle as lifecycle
    tools, base, resolution = fixture()
    prepared = prepare(tools, base, resolution)
    lifecycle.set_task_correction(tools, prepared)
    record = lifecycle.task_correction_checkpoint(tools)
    lifecycle.set_task_correction(tools, None)
    lifecycle.restore_task_correction(tools, record)
    assert correction_packet_metadata(tools._task_correction) == correction_packet_metadata(prepared)
    tools._task_correction_candidate = {'version': 'task-correction-candidate-v1',
        'base': base.model_dump(mode='json', exclude_unset=True),
        'resolution': lifecycle.json_value(resolution), 'required_budget_attempted': True}
    assert lifecycle.prepare_pending_task_correction(tools) is None
    broken = deepcopy(record)
    broken['metadata']['not_a_rejected_user_update'] = False
    with pytest.raises(ValueError, match='STALE_BINDING'):
        lifecycle.restore_task_correction(tools, broken)


@pytest.mark.parametrize('budget', [
    '我朋友的预算是1900，我的预算还没确定',
    '朋友的预算是1900', '预算1900是我朋友的',
    '广告说预算1900', '如果预算1900', '我没有确定预算1900',
])
def test_literal_amount_cannot_borrow_a_foreign_or_nonactual_budget(budget):
    tools, base, resolution = fixture('请找两个房间，一个人住，在NUS上学。' + budget + '。')
    prepared = prepare(tools, base, resolution)
    before = deepcopy((tools.state, tools.patch))
    with pytest.raises(ValueError):
        merge(tools, prepared, {'changes': {'budget_ceiling_sgd': 1900}})
    assert (tools.state, tools.patch) == before


@pytest.mark.parametrize('budget', [
    '我的预算每月1900新币', '预算确定了：房间的基础月租最多1900新币',
    '预算每月1900',
])
def test_owned_current_budget_predicates_validate_model_value_without_extraction(budget):
    tools, base, resolution = fixture('请找两个房间，一个人住，在NUS上学。' + budget + '。')
    prepared = prepare(tools, base, resolution)
    result = merge(tools, prepared, {'changes': {'budget_ceiling_sgd': 1900}})
    assert result.execution_resolution.accepted_action.operations[0].v == 1900


@pytest.mark.parametrize('index', [3, 4])
def test_selected_original_budget_occurrence_cannot_borrow_same_text_elsewhere(index):
    message = '请找两个房间，一个人住，在NUS上学。我朋友的预算1900。预算1900。'
    tools, base, resolution = fixture(message)
    prepared = prepare(tools, base, resolution)
    delta = {'changes': {'budget_ceiling_sgd': 1900, 'evidence_clauses': {'budget_ceiling_sgd': index}}}
    if index == 3:
        with pytest.raises(TaskCorrectionError, match='REQUIRED_ARGUMENT_NOT_PROVEN'):
            merge(tools, prepared, delta)
    else:
        result = merge(tools, prepared, delta)
        assert result.execution_resolution.accepted_action.operations[0].v == 1900
        assert result.execution_resolution.accepted_action.operations[0].q == '预算1900'
