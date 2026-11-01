"""Actual task-loaded actor evidence reaches the same strict staging writer."""
from copy import deepcopy
from uuid import uuid4

import pytest
from test_owned_renter_context import H1
from test_owned_semantic_proof_repair import ACTUAL_CASES

from api.domain.conversation_agent import ConversationContext, UpdatePreferences
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.rental_progressive import RentalTaskState
from api.services.conversation_tools import ConversationTools


def owned_tools():
    case = ACTUAL_CASES[1]
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=case['message'], message_id='current', user_id=uuid4(), task_id=uuid4(),
        task_protocol='rental-task-context-v2')
    tools.user_reports = (H1, '爸爸每月租金最多1250，水电杂费另计，不是每人1250。', tools.message)
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), run_id=str(uuid4()),
        message_id=tools.message_id, epoch=tools.context_epoch_start_turn, base_revision=0)
    return tools, case


def test_parent_renter_context_rebuilt_by_actual_staging_writer_without_mutation():
    tools, case = owned_tools()
    changes = RentalNeedChanges.model_validate(case['changes'])
    call = changes.to_action(tools.message, **tools.current_renter_actor_binding())
    before = deepcopy((tools.state, tools.patch, tools.user_reports))
    staged = tools.prepare_preference_change(call)
    state = staged[3].state
    values = {v.field.value: v.value for v in state.values}
    assert values['household.occupants'] == 1
    assert values['budget.max_monthly_sgd'] == 1250
    assert values['household.pets'] == 'none'
    assert values['cooking.required'] is False
    assert values['private_bathroom.required'] is False
    assert (tools.state, tools.patch, tools.user_reports) == before


@pytest.mark.parametrize('field,value', [
    ('owner_id', 'foreign'), ('task_id', 'foreign'), ('message_id', 'old'), ('epoch', 9),
])
def test_writer_rejects_context_not_bound_to_actual_loaded_task(field, value):
    tools, _ = owned_tools()
    tools.task_state = tools.task_state.model_copy(update={field: value})
    with pytest.raises(ValueError, match='RENTER_CONTEXT_OWNED_BINDING_REQUIRED'):
        tools.current_renter_actor_binding()


def test_reset_reports_do_not_keep_old_parent_actor():
    tools, case = owned_tools()
    tools.user_reports = (tools.message,)
    with pytest.raises(ValueError):
        RentalNeedChanges.model_validate(case['changes']).to_action(
            tools.message, **tools.current_renter_actor_binding())


def test_reset_call_uses_current_report_before_execute_clears_history():
    tools, _ = owned_tools()
    binding = tools.current_renter_actor_binding(reset_search=True)
    assert binding['actor_context'].reports == (tools.message,)
    tools.context_reset = True
    assert tools.current_renter_actor_binding() == binding


def test_explicit_profile_cannot_skip_actual_renter_proof_at_writer_entry():
    tools, _ = owned_tools()
    tools.message = '我在办公室工作。'
    tools.user_reports = (H1, tools.message)
    before = deepcopy((tools.state, tools.patch, tools.profile))
    with pytest.raises(ValueError):
        tools.prepare_preference_change(UpdatePreferences(tool='preferences.propose',
            profile='professional'))
    assert (tools.state, tools.patch, tools.profile) == before
