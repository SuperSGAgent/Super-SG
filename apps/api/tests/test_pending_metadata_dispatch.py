"""Pending metadata is neither lost nor an extra charged pre-correction write."""
import json
from copy import copy, deepcopy

import pytest
from test_original_C34_delivery_boundaries import original_case
from test_task_correction_transport_integration import correction_tools

from api.domain.conversation_agent import UpdatePreferences, source_clauses
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_progressive import RentalWorkNode
from api.services.conversation_transport import (
    TaskUnderstandingV2,
    decode_understanding_v2,
)
from api.services.rental_task_lifecycle import (
    next_required_action,
    preflight_understanding,
    prepare_pending_task_correction,
    remember_task_correction_candidate,
    restore_task_correction,
    set_task_correction,
    task_correction_checkpoint,
)


def pending(*, valid_budget=False, dispatched=False, unsupported_entity=False):
    turn = original_case('F2')[-1]
    message = turn['message'] + ('预算最多1500。' if valid_budget else '')
    tools = correction_tools(message)
    state = PreferenceState(revision=1, profile='student', values=(
        PreferenceValue(field='destination.school', value='Canadian International School',
            strength='hard', source_message_id='prior', evidence_text='就读于 Canadian International School'),
        PreferenceValue(field='budget.max_monthly_sgd', value=2200, strength='hard',
            source_message_id='prior', evidence_text='月租最多2200新币')))
    tools.original = tools.state = state
    tools.profile = state.profile
    tools.task_state = tools.task_state.model_copy(update={'base_revision': 1})
    if dispatched:
        tools.task_state = tools.task_state.observe_node(RentalWorkNode(node_id='existing',
            tool='places.lookup', parameters_sha256='a' * 64, tool_run_id='existing', status='succeeded'))
    value = deepcopy(turn['proposals'][0]['proposal'])
    if unsupported_entity:
        # Independently labelled genuinely unsupported value. The original
        # contiguous 41/postal address is safe once its full evidence survives.
        value['changes']['school'] = '7 Jurong West Street 42，邮编649414'
    if valid_budget:
        value['changes']['budget_ceiling_sgd'] = 1500
        value['changes']['evidence_clauses']['budget_ceiling_sgd'] = len(source_clauses(message)) - 1
    base = TaskUnderstandingV2.model_validate(value)
    step = decode_understanding_v2(base, message=message, preference_state=state,
        **tools.current_renter_actor_binding())
    return tools, preflight_understanding(tools, step)


def test_invalid_entity_remains_rejected_notes_and_targets_remain_pending_without_dispatch():
    tools, step = pending(unsupported_entity=True)
    assert not any(isinstance(call, UpdatePreferences) for call in step.calls)
    assert step.need_resolution.accepted_action.note_quotes(tools.message) == ('我确认是 Lakeside 校区',)
    assert any(issue['reason'] == 'ENTITY_VALUE_REQUIRES_USER_LITERAL' for issue in step.need_resolution.issues)
    assert {target.field for target in tools.task_state.update_obligation.unresolved} == {'notes', 'destination.school'}
    assert not tools.task_state.update_obligation.accepted and not tools.task_state.nodes
    assert tools.state == tools.original and not tools.notes
    blocked = next_required_action(tools, tools_remaining=0, seconds_remaining=40,
        tokens_remaining=40000, permissions={'listing:search'})
    assert blocked.call is None and not tools.task_state.update_obligation.accepted


def test_zero_execution_pending_notes_correction_checkpoint_restores_not_commits():
    tools, step = pending(unsupported_entity=True)
    tools.task_state = tools.task_state.accept_purpose(step.purpose, message=tools.message, owned_ids=(),
        owned_context={key: getattr(tools.task_state, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')})
    remember_task_correction_candidate(tools, step)
    prepared = prepare_pending_task_correction(tools)
    assert prepared.lane == 'pending_requirements'
    assert prepared.original_typed_base.changes.context_clause_indices == (0,)
    set_task_correction(tools, prepared)
    record = json.loads(json.dumps(task_correction_checkpoint(tools)))
    restored = copy(tools)
    restored._task_correction = None
    restore_task_correction(restored, record)
    assert restored._task_correction.scope_sha256 == prepared.scope_sha256
    assert restored.state == tools.original and not restored.task_state.update_obligation.accepted
    assert not restored.task_state.nodes


@pytest.mark.parametrize('valid_budget,dispatched', [(True, False), (False, True)])
def test_real_value_or_prior_dispatch_keeps_immediate_strict_metadata_write(valid_budget, dispatched):
    _, step = pending(valid_budget=valid_budget, dispatched=dispatched, unsupported_entity=True)
    writes = [call for call in step.calls if isinstance(call, UpdatePreferences)]
    assert len(writes) == 1 and writes[0].note_clauses == (0,)
    if valid_budget:
        assert any(operation.f == 'budget.max_monthly_sgd' and operation.v == 1500 for operation in writes[0].operations)
    assert any(issue['reason'] == 'ENTITY_VALUE_REQUIRES_USER_LITERAL' for issue in step.need_resolution.issues)
