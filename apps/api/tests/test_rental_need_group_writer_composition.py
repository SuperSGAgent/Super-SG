"""Dependency grouping reuses the actual writer validation, without side effects."""
from uuid import uuid4

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState
from api.services.conversation_tools import ConversationTools


def owned_tools(message):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()), message=message,
        message_id='current', user_id='owner', task_id=uuid4(), task_protocol='rental-task-context-v2')
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
        task_id=str(tools.task_id), run_id=str(uuid4()), message_id='current',
        epoch=tools.context_epoch_start_turn, base_revision=tools.original.revision)
    return tools


def test_writer_rejects_unusable_shape_without_discarding_independent_party_budget():
    message = '夫妻两人，房租总预算1800，独享房间。'
    tools = owned_tools(message)
    changes = RentalNeedChanges(occupants=2, budget_ceiling_sgd=1800, room_privacy='private_room')
    resolution = resolve_need_changes(changes, message, prior_state=tools.state)
    before = tools.state.model_dump(mode='json')
    checked = tools.validated_requirement_resolution(resolution)
    assert tools.state.model_dump(mode='json') == before
    assert tools.patch.operations == ()
    assert checked.accepted_action is not None
    assert {target.field for target in checked.rejected_targets} == {'rental.privacy'}
    assert any(issue['reason'] == 'PRIVACY_REQUIRES_EXPLICIT_RENTAL_MODE' for issue in checked.issues)
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {value.field.value: value.value for value in tools.state.values}
    assert values['household.occupants'] == 2 and values['budget.max_monthly_sgd'] == 1800
    assert 'rental.privacy' not in values
    assert len(tools.patch.operations) == 2


def test_unsupported_occupants_keeps_related_budget_group_atomic():
    message = '假设夫妻两人，预算1800。'
    tools = owned_tools(message)
    changes = RentalNeedChanges(occupants=2, budget_ceiling_sgd=1800)
    resolution = resolve_need_changes(changes, message, prior_state=tools.state)
    checked = tools.validated_requirement_resolution(resolution)
    assert checked.accepted_action is None
    assert {target.field for target in checked.rejected_targets} >= {'household.occupants','budget.max_monthly_sgd'}
    assert tools.state.values == () and tools.patch.operations == ()
