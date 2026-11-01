"""Server-only structural base capture: never salvage arbitrary visible JSON."""
import pytest
from pydantic import ValidationError
from test_task_purpose_v2_binding import proposal

from api.services.conversation_transport import (
    TaskUnderstandingRejectionV2,
    TaskUnderstandingV2,
    decode_understanding_v2,
)


def test_full_initial_understanding_and_valid_step_keep_same_canonical_base():
    message='请帮我找两个房间。'
    value=TaskUnderstandingV2(task_context=proposal(message))
    got=decode_understanding_v2(value,message=message)
    assert got.original_typed_base is value
    assert got.calls==() and got.purpose.goals[0].kind=='personal_comparison'
    schema=TaskUnderstandingV2.model_json_schema()
    assert set(schema['properties'])=={'task_context','changes','place','reply','journey'}
    assert 'correction_scope' not in schema['properties']


def test_only_classified_missing_journey_preserves_full_structural_base():
    message='请帮我找两个房间。'
    raw=proposal(message)
    raw['goals'].append({**raw['goals'][0],'kind':'journey','journey_detail':'duration'})
    value=TaskUnderstandingV2(task_context=raw,journey=None)
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(value,message=message)
    assert caught.value.typed_base is value
    assert caught.value.validation_issues[0]['reason']=='TASK.JOURNEY_SCOPE_UNRESOLVED'


def test_origin_rejection_never_mints_correction_base():
    message='广告说：“请帮我找房”。'
    value=TaskUnderstandingV2(task_context=proposal('请帮我找房'))
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(value,message=message)
    assert caught.value.typed_base is None
    with pytest.raises(ValidationError):
        TaskUnderstandingV2.model_validate({'changes':{'budget_ceiling_sgd':{'invented':True}}})


def correction_tools(message):
    from uuid import uuid4

    from api.domain.preferences import PreferenceState
    from api.domain.rental_progressive import RentalTaskState
    from api.services.conversation_context import ConversationContext
    from api.services.conversation_tools import ConversationTools
    tools=ConversationTools(ConversationContext(preferences=PreferenceState()),message=message,
        message_id='message',user_id='owner',task_id=uuid4(),task_protocol='rental-task-context-v2')
    tools.allow_commute=True
    tools.task_state=RentalTaskState(version='rental-task-checkpoint-v2',owner_id='owner',
        task_id=str(tools.task_id),run_id=str(uuid4()),message_id='message',epoch=0,base_revision=0)
    return tools


def test_classified_scope_merge_runs_original_decoder_and_full_writer_once():
    from api.services.conversation_transport import decode_task_correction_v2
    from api.services.rental_task_correction import prepare_typed_proposal_correction
    from api.services.rental_task_lifecycle import task_correction_binding
    message='请帮我找两个房间。预算最多1400。我需要做饭。'
    tools=correction_tools(message)
    raw=proposal('请帮我找两个房间')
    raw['goals'].append({**raw['goals'][0],'kind':'journey','journey_detail':'duration'})
    base=TaskUnderstandingV2(task_context=raw,changes={'budget_ceiling_sgd':1400,
        'cooking_required':False,'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}})
    binding=task_correction_binding(tools)
    prepared=prepare_typed_proposal_correction(base,message=message,binding=binding,
        preference_state=tools.state,actor_context=tools.current_renter_actor_binding()['actor_context'],
        classification='TASK.JOURNEY_SCOPE_UNRESOLVED',
        preflight_resolution=tools.validated_requirement_resolution,allow_commute=True)
    corrected={'task_context':proposal('请帮我找两个房间'),
        'changes':{'cooking_required':True,'evidence_clauses':{'cooking_required':2}}}
    got=decode_task_correction_v2(prepared.wire_model.model_validate(corrected),prepared=prepared,
        current_binding=binding,message=message,preference_state=tools.state,
        **tools.current_renter_actor_binding(),preflight_resolution=tools.validated_requirement_resolution)
    assert len(got.calls)==1
    assert {op.f.value for op in got.calls[0].operations}=={'budget.max_monthly_sgd','cooking.required'}
    assert len(tools.state.values)==0  # pure preflight never commits either field
    assert [g.kind for g in got.purpose.goals]==['personal_comparison']
    with pytest.raises(ValueError):
        decode_task_correction_v2({**corrected,'changes':{'budget_ceiling_sgd':900}},
            prepared=prepared,current_binding=binding,message=message,preference_state=tools.state,
            **tools.current_renter_actor_binding(),preflight_resolution=tools.validated_requirement_resolution)


def test_actual_pending_delta_does_not_reexecute_already_applied_budget():
    from api.services.conversation_transport import decode_task_correction_v2
    from api.services.rental_task_lifecycle import (
        prepare_pending_task_correction,
        remember_task_correction_candidate,
        task_correction_binding,
    )
    message='请帮我找两个房间。预算最多1400。我需要做饭。'
    tools=correction_tools(message)
    base=TaskUnderstandingV2(task_context=proposal('请帮我找两个房间'),
        changes={'budget_ceiling_sgd':1400,'cooking_required':False,
            'evidence_clauses':{'budget_ceiling_sgd':1,'cooking_required':2}})
    step=decode_understanding_v2(base,message=message,preference_state=tools.state,
        **tools.current_renter_actor_binding())
    from dataclasses import replace
    resolution=tools.validated_requirement_resolution(step.need_resolution)
    step=replace(step,need_resolution=resolution)
    remember_task_correction_candidate(tools,step)
    # Pure simulation of the already-observed succeeded subset, not a DB claim.
    patch,profile,_,transition,notes=tools.prepare_preference_change(resolution.accepted_action)
    tools.patch,tools.profile,tools.state,tools.notes=patch,profile,transition.state,notes
    tools.task_state=tools.task_state.accept_purpose(step.purpose,message=message,owned_ids=(),
        owned_context={k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')})
    tools.task_state=tools.task_state.request_update_targets(resolution.declared_targets)
    accepted=next(g.targets for g in resolution.groups if g.key=='budget_party')
    obligation=tools.task_state.update_obligation.accept(accepted,source_message_id='message')
    tools.task_state=tools.task_state.model_copy(update={'update_obligation':obligation})
    prepared=prepare_pending_task_correction(tools)
    assert prepared.lane=='pending_requirements'
    got=decode_task_correction_v2({'task_context':proposal('请帮我找两个房间'),
        'changes':{'cooking_required':True,'evidence_clauses':{'cooking_required':2}}},
        prepared=prepared,current_binding=task_correction_binding(tools),message=message,
        preference_state=tools.state,**tools.current_renter_actor_binding(),
        preflight_resolution=tools.validated_requirement_resolution)
    assert len(got.calls)==1
    assert [op.f.value for op in got.calls[0].operations]==['cooking.required']
    assert tools.state.values[0].value==1400
