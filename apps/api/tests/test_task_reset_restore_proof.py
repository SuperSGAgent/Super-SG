"""Pure ordering/ownership controls for committed-reset checkpoint restoration."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.domain.preferences import PreferencePatch, PreferenceState
from api.domain.rental_progressive import RentalTaskState, RentalWorkNode
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import ConversationContext
from api.services.conversation_tools import ConversationTools


def setup_case(monkeypatch, *, node_status='succeeded', reset=True, snapshot_reset=None, foreign=False, second_foreign=False):
    message = '重新开始找房。预算最多1500。'
    old = '我在帮爸爸了解租房，我本人不会搬进去。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState(), recent_dialogue=(
        {'role': 'user', 'content': old},)), message=message, message_id='current', user_id='owner',
        task_id=uuid4(), task_protocol='rental-task-context-v2')
    run = SimpleNamespace(id=uuid4(), deadline_at=datetime.now(UTC)+timedelta(seconds=40), tool_calls_used=0)
    state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner', task_id=str(tools.task_id),
        run_id=str(run.id), message_id='current', epoch=tools.context_epoch_start_turn, base_revision=0,
        model_calls=1, total_tokens=73)
    tools.task_state = state
    params = {'patch': {}}
    row = SimpleNamespace(id=uuid4(), status='succeeded' if node_status=='succeeded' else 'running',
        tool_name='preferences.propose', parameters=params)
    snapshot = lifecycle.observation_snapshot(tools)
    snapshot['fields']['context_reset'] = reset if snapshot_reset is None else snapshot_reset
    if foreign:
        snapshot['owner_id'] = 'foreign'
    row.result = {'status':'staged_not_committed', 'context_reset':reset, '_rental_observation':snapshot}
    nodes = [RentalWorkNode(node_id='first', tool='preferences.propose', parameters_sha256=lifecycle.digest(params),
        tool_run_id=str(row.id), source_id='source-1', status=node_status)]
    rows = [row]
    if second_foreign:
        other = SimpleNamespace(id=uuid4(), status='succeeded', tool_name='preferences.propose', parameters=params,
            result={'context_reset':False,'_rental_observation':{**snapshot,'owner_id':'foreign'}})
        rows.append(other)
        nodes.append(RentalWorkNode(node_id='second', tool='preferences.propose',
            parameters_sha256=lifecycle.digest(params), tool_run_id=str(other.id), source_id='source-2', status='succeeded'))
    state = state.model_copy(update={'nodes':tuple(nodes)})
    data = {'schema':'rental-task-checkpoint-v2','state':state.model_dump(mode='json'),
        'deadline_at':run.deadline_at.isoformat(),'draft_patch':PreferencePatch(base_revision=0).model_dump(mode='json'),
        'draft_profile':None,'draft_notes':[],'recovered_input':None,'tool_calls_used':len(rows)}
    event = SimpleNamespace(payload=data)
    session = SimpleNamespace(scalar=lambda query:event, scalars=lambda query:rows)
    calls = []
    def apply(prior, patch, **kwargs):
        calls.append(('draft',kwargs))
        return SimpleNamespace(state=prior)
    def hydrate(current, row, *, source_id):
        calls.append(('hydrate',source_id))
        current.context_reset = bool(row.result['_rental_observation']['fields']['context_reset'])
    monkeypatch.setattr(lifecycle,'apply_preference_patch',apply)
    monkeypatch.setattr(lifecycle,'apply_observation',hydrate)
    return tools,run,session,calls,data,rows


def test_committed_owned_reset_is_proven_before_draft_actor_binding(monkeypatch):
    tools,run,session,calls,_,_ = setup_case(monkeypatch)
    assert len(tools.user_reports)==2 and not tools.context_reset
    deadline = run.deadline_at
    assert lifecycle.restore_checkpoint(session,None,run,tools)
    assert calls[0][0]=='draft' and calls[1]==('hydrate','source-1')
    context = calls[0][1]['actor_context']
    assert context.reports==(tools.message,) and context.actor_label is None
    assert tools.user_reports==(tools.message,)
    assert tools.pending_input is None and tools.recovered_input is None
    assert run.deadline_at==deadline and run.tool_calls_used==1
    assert tools.task_state.total_tokens==73 and tools.task_state.model_calls==1


@pytest.mark.parametrize('fault',['foreign','second_foreign','snapshot_only','wrong_parameters','wrong_outer_owner'])
def test_unowned_or_corrupt_success_cannot_clear_actor_before_validation(monkeypatch,fault):
    options={'foreign':fault=='foreign','second_foreign':fault=='second_foreign'}
    if fault=='snapshot_only':
        options.update(reset=False,snapshot_reset=True)
    tools,run,session,calls,data,rows = setup_case(monkeypatch,**options)
    if fault=='wrong_parameters':
        rows[0].parameters={'tampered':True}
    elif fault=='wrong_outer_owner':
        data['state']['owner_id']='foreign'
    reports=tools.user_reports
    with pytest.raises(ValueError,match='TASK.'):
        lifecycle.restore_checkpoint(session,None,run,tools)
    assert calls==[] and tools.user_reports==reports and not tools.context_reset
    assert run.tool_calls_used==0


def test_reserved_reset_shape_never_establishes_committed_reset(monkeypatch):
    tools,run,session,calls,_,_ = setup_case(monkeypatch,node_status='reserved')
    reports=tools.user_reports
    assert lifecycle.restore_checkpoint(session,None,run,tools)
    assert calls[0][0]=='draft' and len(calls)==1
    assert calls[0][1]['actor_context'].reports==reports
    assert tools.user_reports==reports and not tools.context_reset
    assert tools.task_state.nodes[0].status=='in_doubt'
    assert run.tool_calls_used==1 and tools.task_state.total_tokens==73


def test_nonreset_checkpoint_keeps_owned_historical_actor_context(monkeypatch):
    tools,run,session,calls,_,_ = setup_case(monkeypatch,reset=False)
    reports=tools.user_reports
    assert lifecycle.restore_checkpoint(session,None,run,tools)
    assert calls[0][1]['actor_context'].reports==reports
    assert tools.user_reports==reports and not tools.context_reset
