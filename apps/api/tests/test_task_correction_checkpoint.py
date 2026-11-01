"""Pure exact-factory checkpoint reconstruction, not actual database execution."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from test_task_correction_transport_integration import correction_tools
from test_task_purpose_v2_binding import proposal

from api.domain.rental_progressive import RentalWorkNode
from api.services import rental_task_lifecycle as lifecycle
from api.services.conversation_context import ConversationContext
from api.services.conversation_tools import ConversationTools, model_state_view
from api.services.conversation_transport import (
    TaskUnderstandingV2,
    decode_understanding_v2,
)
from api.services.rental_task_correction import prepare_typed_proposal_correction


def fixture(*, pending, profile_only=False):
    message='请帮我找两个房间。预算最多1400。我需要做饭。'
    if profile_only:
        message='请帮我找两个房间。我是上班族。我需要做饭。'
    tools=correction_tools(message)
    raw=proposal('请帮我找两个房间')
    if not pending:
        raw['goals'].append({**raw['goals'][0],'kind':'journey','journey_detail':'duration'})
    base=TaskUnderstandingV2(task_context=raw,changes={'budget_ceiling_sgd':1400,
        'cooking_required':False,'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}})
    if profile_only:
        changes=base.changes.model_dump(exclude_unset=True)
        del changes['budget_ceiling_sgd'];changes['profile']='professional'
        changes['evidence_clauses']={'profile':1,'cooking_required':2}
        base=TaskUnderstandingV2(task_context=raw,changes=changes)
    rows=[]
    if pending:
        from dataclasses import replace
        step=decode_understanding_v2(base,message=message,preference_state=tools.state,
            **tools.current_renter_actor_binding())
        resolution=tools.validated_requirement_resolution(step.need_resolution)
        step=replace(step,need_resolution=resolution,validation_resolution=resolution)
        lifecycle.remember_task_correction_candidate(tools,step)
        patch,profile,_,transition,notes=tools.prepare_preference_change(resolution.accepted_action)
        tools.patch,tools.profile,tools.state,tools.notes=patch,profile,transition.state,notes
        state=tools.task_state.accept_purpose(step.purpose,message=message,owned_ids=(),
            owned_context={k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')})
        state=state.request_update_targets(resolution.declared_targets)
        accepted=next(group.targets for group in resolution.groups if group.key==('profile' if profile_only else 'budget_party'))
        tools.task_state=state.model_copy(update={'update_obligation':state.update_obligation.accept(
            accepted,source_message_id='message')})
        row=SimpleNamespace(id=uuid4(),tool_name='preferences.propose',status='succeeded',parameters={'patch':'exact'},
            result={'status':'staged_not_committed','preferences':model_state_view(tools.state),'notes':[],
                'context_reset':False,'_rental_observation':lifecycle.observation_snapshot(tools)})
        node=RentalWorkNode(node_id='pref',tool='preferences.propose',tool_run_id=str(row.id),
            parameters_sha256=lifecycle.digest(row.parameters),source_id='source-1',status='succeeded')
        tools.task_state=tools.task_state.observe_node(node)
        rows.append(row)
        prepared=lifecycle.prepare_pending_task_correction(tools)
    else:
        prepared=prepare_typed_proposal_correction(base,message=message,binding=lifecycle.task_correction_binding(tools),
            preference_state=tools.state,actor_context=tools.current_renter_actor_binding()['actor_context'],
            classification='TASK.JOURNEY_SCOPE_UNRESOLVED',
            preflight_resolution=tools.validated_requirement_resolution,allow_commute=True)
    lifecycle.set_task_correction(tools,prepared)
    run=SimpleNamespace(id=UUID(tools.task_state.run_id),deadline_at=datetime.now(UTC)+timedelta(seconds=40),tool_calls_used=len(rows))
    events=[]
    lifecycle.checkpoint(None,SimpleNamespace(append_event=lambda run,name,payload:events.append(payload)),run,tools,reason='model_reserved')
    fresh=ConversationTools(ConversationContext(preferences=tools.original),message=message,message_id='message',
        user_id='owner',task_id=tools.task_id,task_protocol='rental-task-context-v2',allow_commute=True)
    data=events[-1]
    session=SimpleNamespace(scalar=lambda query:SimpleNamespace(payload=data),scalars=lambda query:rows)
    return tools,fresh,run,session,data,rows


@pytest.mark.parametrize('pending,profile_only',[(False,False),(True,False),(True,True)])
def test_cold_recipe_rebuilds_exact_scope_and_canonical_timestamps(pending,profile_only):
    old,fresh,run,session,_,_=fixture(pending=pending,profile_only=profile_only)
    assert lifecycle.restore_checkpoint(session,None,run,fresh)
    assert fresh.state==old.state
    assert fresh._task_correction.binding==old._task_correction.binding
    assert fresh._task_correction.schema==old._task_correction.schema
    assert fresh._task_correction.original_base_sha256==old._task_correction.original_base_sha256
    if pending and not profile_only:
        assert fresh.state.values[0].updated_at==old.state.values[0].updated_at
    elif not pending:
        assert fresh.state.revision==fresh.original.revision  # no empty-writer revision upgrade
    else:
        assert fresh.state.profile.value=='professional' and not fresh.state.values
        assert fresh.state.revision==fresh.original.revision+1  # real profile-only application, not zero apply


@pytest.mark.parametrize('fault',['state','schema','base','foreign_row','obligation'])
def test_corrupt_or_stale_recipe_does_not_refresh_scope(fault):
    _,fresh,run,session,data,rows=fixture(pending=True)
    if fault=='state':
        data['task_correction']['canonical_draft_state']['values'][0]['value']=900
    elif fault=='schema':
        data['task_correction']['metadata']['schema_sha256']='wrong'
    elif fault=='base':
        data['task_correction']['base']['changes']['budget_ceiling_sgd']=900
    elif fault=='obligation':
        data['task_correction']['obligation']=None
    else:
        rows[0].result=deepcopy(rows[0].result)
        rows[0].result['_rental_observation']['owner_id']='foreign'
    with pytest.raises(ValueError):
        lifecycle.restore_checkpoint(session,None,run,fresh)
    assert getattr(fresh,'_task_correction',None) is None
