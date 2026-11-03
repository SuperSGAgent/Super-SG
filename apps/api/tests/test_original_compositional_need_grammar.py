"""Original failed model proposals meet the same whole-report writer contract."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from api.domain.conversation_agent import ConversationContext
from api.domain.cooking_need import cooking_requirement_evidence
from api.domain.preferences import PreferenceState
from api.domain.rental_followthrough import pause_control_spans, valid_pause_quote
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.domain.rental_user_choices import project_user_choices
from api.services.conversation_tools import ConversationTools

DATA=json.loads((Path(__file__).parent/'fixtures/original_compositional_need_proposals.json').read_text())
ORIGINALS=DATA['originals']


def tools_for(message,prior=None):
    tools=ConversationTools(ConversationContext(preferences=prior or PreferenceState()),
        message=message,message_id='current',user_id=uuid4(),task_id=uuid4(),
        task_protocol='rental-task-context-v2')
    tools.task_state=RentalTaskState(version='rental-task-checkpoint-v2',owner_id=str(tools.user_id),
        task_id=str(tools.task_id),run_id=str(uuid4()),message_id='current',epoch=0,
        base_revision=tools.original.revision)
    return tools


def checked_changes(tools,changes):
    resolution=resolve_need_changes(RentalNeedChanges.model_validate(changes),tools.message,
        prior_state=tools.original,**tools.current_renter_actor_binding())
    return tools.validated_requirement_resolution(resolution)


@pytest.mark.parametrize('case',ORIGINALS,ids=lambda x:x['id'])
def test_complete_original_model_proposal_binds_and_saves_without_rewording(case):
    prior=PreferenceState.model_validate(case['prior_state'])if 'prior_state'in case else None
    tools=tools_for(case['complete_user_message'],prior)
    proposal=case['initial_proposal']
    bind_task_proposal_v2(proposal['task_context'],message=tools.message)
    checked=checked_changes(tools,proposal['changes'])
    assert not checked.rejected_targets,checked.issues
    assert checked.accepted_action is not None
    tools.execute(checked.accepted_action,session=None,provider=None)
    values={v.field.value:v.value for v in tools.state.values}
    for field,value in case['expected_after_repair'].items():
        if field in {'budget.max_monthly_sgd','household.occupants','cooking.required','policy.visitors'}:
            assert values[field]==value


@pytest.mark.parametrize('case',[x for x in DATA['cases']if x['component']=='count_actor'],ids=lambda x:x['id'])
def test_focus_does_not_replace_actual_original_speaker_proof(case):
    tools=tools_for(case['complete_user_message'])
    checked=checked_changes(tools,{'occupants':2})
    if case['expected'].get('household.occupants')==2:
        assert not checked.rejected_targets,checked.issues
    else:
        assert any(t.field=='household.occupants' for t in checked.rejected_targets)


@pytest.mark.parametrize('case',[x for x in DATA['cases']if x['component']=='cooking'],ids=lambda x:x['id'])
def test_signed_cooking_operand_keeps_modality_and_whole_report(case):
    text=case['complete_user_message']
    proofs=cooking_requirement_evidence(text,report=text)
    if case['expected'].get('cooking.required')is False:
        assert proofs and all(p.required is False for p in proofs)
        checked=checked_changes(tools_for(text),{'cooking_required':False})
        assert not checked.rejected_targets,checked.issues
    else:
        assert not any(p.required is False for p in proofs)


@pytest.mark.parametrize('case',[x for x in DATA['cases']if x['component']=='visitors'],ids=lambda x:x['id'])
def test_guest_action_is_not_property_prohibition_or_someone_elses_choice(case):
    facts=project_user_choices((case['complete_user_message'],))
    matched=any(f.topic=='visitors'and f.value=='not_required'for f in facts)
    assert matched is (case['expected'].get('policy.visitors')=='not_required')
    checked=checked_changes(tools_for(case['complete_user_message']),{'visitors_policy':'not_required'})
    assert bool(checked.rejected_targets)is not matched


@pytest.mark.parametrize('case',[x for x in DATA['cases']if x['component']=='global_stop'],ids=lambda x:x['id'])
def test_restrictive_aspect_or_phase_never_creates_new_permissions(case):
    text=case['complete_user_message']
    actual=tuple(pause_control_spans(text))
    if case['expected'].get('global_pause'):
        assert actual
        assert any(valid_pause_quote(text[slice(*span)],text)for span,_ in actual)
    else:
        assert not actual


@pytest.mark.parametrize('text,counts',[
    ('一人价不是实际入住人数',set()),('两个人价格需要核实',set()),
    ('实际我们两个人入住，一人价不要当两人总价',{2}),
    ('我一个人入住',{1}),('two people',{2}),('3 occupants',{3}),
])
def test_monetary_compound_is_not_counted_person_but_real_people_stay_literal(text,counts):
    from api.domain.rental_language import household_counts
    assert household_counts(text)==counts


def test_postposed_source_qualifier_cannot_hide_inside_whole_count_carrier():
    message='实际就是我们两个人入住，不过这只是朋友的情况。'
    tools=tools_for(message)
    for changes in ({'occupants':2},{'occupants':2,'evidence_clauses':{'occupants':0}}):
        checked=checked_changes(tools,changes)
        assert any(t.field=='household.occupants' for t in checked.rejected_targets)
