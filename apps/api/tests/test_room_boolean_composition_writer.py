"""Original rejected MNO proposals, through the real owned staging writer."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState
from api.services.conversation_tools import ConversationTools

CASES = json.loads((Path(__file__).parent / 'fixtures/mno_room_boolean_actual_proposals.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
@pytest.mark.parametrize('key', ['initial_changes', 'correction_changes'])
def test_actual_original_raw_changes_use_same_strict_writer(case, key):
    prior = PreferenceState.model_validate(case['prior_state'])
    tools = ConversationTools(ConversationContext(preferences=prior), message=case['message'],
        message_id='current', user_id=uuid4(), task_id=uuid4(), task_protocol='rental-task-context-v2')
    tools.user_reports = (*case['reports'], tools.message)
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), run_id=str(uuid4()),
        message_id=tools.message_id, epoch=tools.context_epoch_start_turn, base_revision=prior.revision)
    changes = RentalNeedChanges.model_validate(case[key])
    resolution = resolve_need_changes(changes, tools.message, prior_state=prior,
        **tools.current_renter_actor_binding())
    before = (tools.state.model_dump(mode='json'), tools.patch.model_dump(mode='json'))
    checked = tools.validated_requirement_resolution(resolution)
    assert (tools.state.model_dump(mode='json'), tools.patch.model_dump(mode='json')) == before
    fields = {'private_bathroom.required', 'landlord_resident.accepted'}
    if case['id'] == 'M':
        fields.add('utilities_included.required')
    assert not fields.intersection(target.field for target in checked.rejected_targets), checked.issues
    assert checked.accepted_action is not None
    tools.execute(checked.accepted_action, session=None, provider=None)
    values = {v.field.value: v for v in tools.state.values}
    assert values['private_bathroom.required'].value is False
    assert values['landlord_resident.accepted'].value is True
    if case['id'] == 'M':
        assert values['utilities_included.required'].value is False
    for field in fields:
        value = values[field]
        assert tools.message[slice(*value.evidence_span)] == value.evidence_text

