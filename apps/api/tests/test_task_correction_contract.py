"""Finite same-writer correction controls; no SQL or external requests."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.domain.conversation_agent import ConversationContext
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import RentalTaskState, bind_task_proposal_v2
from api.domain.rental_update_obligation import CurrentUpdateObligation
from api.services.conversation_tools import ConversationTools
from api.services.conversation_transport import TaskUnderstandingV2
from api.services.rental_task_correction import (
    TaskCorrectionError,
    correction_packet_metadata,
    make_task_correction_binding,
    merge_task_correction,
    prepare_pending_requirement_correction,
    prepare_typed_proposal_correction,
)

MESSAGE = '请找两个房间，预算每月1500，一个人住。我不煮饭。帮我查从榜鹅地铁站到兀兰地铁站的公共交通。'


def setup(message=MESSAGE, *, changes=None, trip=True):
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current', user_id=uuid4(), task_id=uuid4(),
        task_protocol='rental-task-context-v2', allow_commute=True)
    tools.task_state = RentalTaskState(version='rental-task-checkpoint-v2',
        owner_id=str(tools.user_id), task_id=str(tools.task_id), run_id=str(uuid4()),
        message_id='current', epoch=0, base_revision=0)
    goals = [{'kind': 'personal_comparison', 'actor': 'current_user', 'modality': 'request', 'quote': '请找两个房间'}]
    if trip:
        goals.append({'kind': 'journey', 'actor': 'current_user', 'modality': 'request',
            'quote': '帮我查从榜鹅地铁站到兀兰地铁站的公共交通', 'journey_detail': 'duration'})
    base = TaskUnderstandingV2.model_validate({'task_context': {'version': 'rental-task-context-v2',
        'goals': goals}, 'changes': changes if changes is not None else {
            'budget_ceiling_sgd': 1500, 'occupants': 1, 'cooking_required': False}})
    return tools, base


def binding(tools, accepted=None):
    actor = tools.current_renter_actor_binding()
    return make_task_correction_binding(owned_context=actor['owned_context'], run_id=tools.task_state.run_id,
        message=tools.message, preference_state=tools.state, actor_context=actor['actor_context'], accepted_task=accepted)


def typed(tools, base):
    return prepare_typed_proposal_correction(base, message=tools.message, binding=binding(tools),
        preference_state=tools.state, actor_context=tools.current_renter_actor_binding()['actor_context'],
        classification='TASK.JOURNEY_SCOPE_UNRESOLVED', preflight_resolution=tools.validated_requirement_resolution,
        allow_commute=True)


def correction(base, **kwargs):
    data = base.task_context.model_dump(mode='json', exclude_none=True)
    data['goals'] = [g for g in data['goals'] if g['kind'] != 'journey']
    return {'task_context': data, **kwargs}


def merge(tools, prepared, value):
    return merge_task_correction(prepared, value, message=tools.message, current_binding=prepared.binding,
        preference_state=tools.state, actor_context=tools.current_renter_actor_binding()['actor_context'],
        preflight_resolution=tools.validated_requirement_resolution)


def pending(tools, base):
    actor = tools.current_renter_actor_binding()
    resolution = tools.validated_requirement_resolution(resolve_need_changes(base.changes, tools.message,
        prior_state=tools.state, **actor))
    accepted = tuple(t for g in resolution.groups if not g.issues for t in g.targets)
    if resolution.accepted_action is not None:
        tools.execute(resolution.accepted_action)
    purpose = bind_task_proposal_v2(base.task_context, message=tools.message)
    obligation = CurrentUpdateObligation(source_message_id=tools.message_id,
        accepted=accepted, unresolved=resolution.rejected_targets)
    prepared = prepare_pending_requirement_correction(base, message=tools.message, binding=binding(tools, purpose),
        preference_state=tools.state, actor_context=actor['actor_context'], actual_resolution=resolution,
        current_obligation=obligation, accepted_task=purpose, allow_commute=True)
    return prepared, resolution, obligation, purpose


def test_typed_base_zero_writes_then_full_action_once():
    tools, base = setup()
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    prepared = typed(tools, base)
    assert (tools.state, tools.patch, tools.task_state) == before
    assert 'changes' not in prepared.wire_model.model_fields
    result = merge(tools, prepared, correction(base))
    assert (tools.state, tools.patch, tools.task_state) == before
    assert {op.f.value for op in result.execution_resolution.accepted_action.operations} == {
        'budget.max_monthly_sgd', 'household.occupants', 'cooking.required'}
    tools.execute(result.execution_resolution.accepted_action)
    assert len([op for op in tools.patch.operations if op.field.value == 'budget.max_monthly_sgd']) == 1


def test_pending_only_executes_cooking_never_rewrites_accepted_budget():
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'occupants': 1, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    assert set(prepared.permitted_arguments) == {'cooking_required', 'cooking_minimum'}
    old_budget = next(op for op in tools.patch.operations if op.field.value == 'budget.max_monthly_sgd')
    result = merge(tools, prepared, correction(base, changes={'cooking_required': False}))
    assert [op.f.value for op in result.execution_resolution.accepted_action.operations] == ['cooking.required']
    tools.execute(result.execution_resolution.accepted_action)
    assert next(op for op in tools.patch.operations if op.field.value == 'budget.max_monthly_sgd') == old_budget
    assert result.pending_targets == ()


def test_original_q1_explicit_profession_no_longer_requires_repeated_correction():
    import json
    from pathlib import Path
    original = json.loads((Path(__file__).parent / 'fixtures/original_fresh_Q1_rejected_profile.json').read_text())
    tools, _ = setup(original['message'], trip=False)
    base = TaskUnderstandingV2.model_validate(original['original_proposals'][0])
    resolution = tools.validated_requirement_resolution(resolve_need_changes(base.changes,
        tools.message, prior_state=tools.state, **tools.current_renter_actor_binding()))
    assert not resolution.issues
    assert resolution.accepted_action.profile.value == 'professional'


@pytest.mark.parametrize('message,accepted', [
    ('我是42岁的新加坡印度裔男上班族。', True),
    ('我是28岁中国女上班族。', True),
    ('我是印度裔但不是上班族。', False),
    ('我是中国女学生，想成为上班族。', False),
    ('房东是中国女上班族。', False),
    ('我朋友是中国女上班族。', False),
    ('假设我是中国女上班族。', False),
    ('我是以前的中国女上班族。', False),
])
def test_nominal_profession_modifiers_do_not_change_subject_or_modality(message, accepted):
    tools, _ = setup(message, trip=False)
    changes = RentalNeedChanges(profile='professional', evidence_clauses={'profile': 0})
    resolution = tools.validated_requirement_resolution(resolve_need_changes(changes,
        message, prior_state=tools.state, **tools.current_renter_actor_binding()))
    assert (resolution.accepted_action is not None
        and resolution.accepted_action.profile is not None) == accepted


def test_nonempty_budget_party_dependency_closure():
    msg = '请找两个房间，预算每月1500，理想每月1200，一个人住。'
    tools, base = setup(msg, trip=False, changes={'budget_ceiling_sgd': 999, 'ideal_budget_sgd': 1200, 'occupants': 1})
    prepared, _, _, _ = pending(tools, base)
    assert {'budget_ceiling_sgd', 'ideal_budget_sgd', 'occupants'} <= set(prepared.permitted_arguments)
    result = merge(tools, prepared, correction(base, changes={'budget_ceiling_sgd': 1500}))
    assert result.merged_understanding.changes.ideal_budget_sgd == 1200
    assert result.merged_understanding.changes.occupants == 1
    assert result.pending_targets == ()
    assert len(result.execution_resolution.accepted_action.operations) == 3


@pytest.mark.parametrize('changes', [
    {'budget_ceiling_sgd': 1000}, {'reset_search': True}, {'recover_source_message_id': 'old'},
    {'cooking_required': []}, {'cooking_required': {}}, {'cooking_required': 'false'},
    {'cooking_minimum': 'invented'}, {'cooking_required': None},
    {'cooking_required': False, 'evidence_clauses': {'occupants': 0}},
    {'cooking_required': False, 'clear_fields': ['cooking_required']},
    {'cooking_required': False, 'soft_fields': ['cooking_required', 'cooking_required']},
])
def test_malformed_or_outside_scope_never_changes_state(changes):
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    before = deepcopy((tools.state, tools.patch))
    with pytest.raises((ValidationError, ValueError)):
        merge(tools, prepared, correction(base, changes=changes))
    assert (tools.state, tools.patch) == before


@pytest.mark.parametrize('key,value', [('owner_id', 'foreign'), ('task_id', 'foreign'),
    ('run_id', 'foreign'), ('message_id', 'foreign'), ('epoch', 8), ('base_preference_revision', 8)])
def test_foreign_stale_identity(key, value):
    tools, base = setup()
    prepared = typed(tools, base)
    with pytest.raises(TaskCorrectionError, match='STALE_BINDING'):
        merge_task_correction(prepared, correction(base), message=tools.message,
            current_binding=replace(prepared.binding, **{key: value}), preference_state=tools.state,
            actor_context=tools.current_renter_actor_binding()['actor_context'],
            preflight_resolution=tools.validated_requirement_resolution)


def test_unknown_classification_rawbase_and_public_metadata_rejected():
    tools, base = setup()
    assert prepare_typed_proposal_correction(base, message=tools.message, binding=binding(tools),
        preference_state=tools.state, actor_context=tools.current_renter_actor_binding()['actor_context'],
        classification='ARBITRARY', preflight_resolution=tools.validated_requirement_resolution, allow_commute=True) is None
    with pytest.raises(TaskCorrectionError, match='FULL_TYPED_BASE'):
        typed(tools, base.model_dump(mode='json'))
    prepared = typed(tools, base)
    with pytest.raises(ValidationError):
        merge(tools, prepared, correction(base, scope=correction_packet_metadata(prepared)))


def test_trip_guard_not_bypassed_and_real_trip_remains_available():
    tools, base = setup()
    prepared = typed(tools, base)
    with pytest.raises(Exception, match='MALFORMED_RESPONSE'):
        merge(tools, prepared, {'task_context': base.task_context.model_dump(mode='json')})
    result = merge(tools, prepared, {'task_context': base.task_context.model_dump(mode='json'),
        'journey': {'tool': 'journey.plan', 'origin': '榜鹅地铁站', 'destination': '兀兰地铁站'}})
    assert result.merged_understanding.journey.origin == '榜鹅地铁站'
    assert any(g.kind == 'journey' for g in result.merged_understanding.task_context.goals)


def test_duplicates_null_and_source_foreign_rejected():
    tools, base = setup()
    prepared = typed(tools, base)
    with pytest.raises(TaskCorrectionError, match='DUPLICATE_KEY'):
        merge(tools, prepared, '{"task_context":{},"task_context":{}}')
    with pytest.raises(ValidationError):
        merge(tools, prepared, {'task_context': None})
    raw = base.model_dump(mode='json')
    raw['task_context']['goals'].append({'kind': 'source_inspection', 'actor': 'current_user',
        'modality': 'request', 'quote': '请找两个房间', 'listing_ids': [str(uuid4())]})
    with pytest.raises(TaskCorrectionError, match='SOURCE_BINDING'):
        typed(tools, TaskUnderstandingV2.model_validate(raw))


def test_partial_applied_atomic_group_rejects_budget_rewrite():
    tools, base = setup(trip=False, changes={'budget_ceiling_sgd': 999, 'ideal_budget_sgd': 1200, 'occupants': 1})
    _, resolution, obligation, purpose = pending(tools, base)
    budget = next(t for t in obligation.unresolved if t.field == 'budget.max_monthly_sgd')
    altered = obligation.model_copy(update={'accepted': (budget,),
        'unresolved': tuple(t for t in obligation.unresolved if t != budget)})
    with pytest.raises(TaskCorrectionError, match='PARTIALLY_APPLIED'):
        prepare_pending_requirement_correction(base, message=tools.message, binding=binding(tools, purpose),
            preference_state=tools.state, actor_context=tools.current_renter_actor_binding()['actor_context'],
            actual_resolution=resolution, current_obligation=altered, accepted_task=purpose, allow_commute=True)


def test_real_pydantic_schema_selected_constraints_and_initial_full_contract():
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    assert prepared.schema == prepared.wire_model.model_json_schema()
    need = next(v for k, v in prepared.schema['$defs'].items() if k.startswith('TaskCorrectionNeed'))
    assert need['properties']['cooking_required']['description'] == RentalNeedChanges.model_fields['cooking_required'].description
    with pytest.raises(ValidationError):
        prepared.wire_model.model_validate(correction(base, changes={'cooking_required': 0}))
    assert len(RentalNeedChanges.model_fields) == 48


def test_disabled_route_schema_keeps_legacy_capability():
    from api.services.conversation_transport import TaskLegacyUnderstandingV2
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    base = TaskLegacyUnderstandingV2.model_validate(base.model_dump(mode='json', exclude={'journey'}))
    actor = tools.current_renter_actor_binding()
    resolution = tools.validated_requirement_resolution(resolve_need_changes(base.changes, tools.message,
        prior_state=tools.state, **actor))
    purpose = bind_task_proposal_v2(base.task_context, message=tools.message)
    prepared = prepare_pending_requirement_correction(base, message=tools.message,
        binding=binding(tools, purpose), preference_state=tools.state, actor_context=actor['actor_context'],
        actual_resolution=resolution, current_obligation=CurrentUpdateObligation(
            source_message_id='current', unresolved=resolution.rejected_targets), accepted_task=purpose, allow_commute=False)
    assert 'journey' not in prepared.wire_model.model_fields
    with pytest.raises(ValidationError):
        prepared.wire_model.model_validate(correction(base, journey={'tool': 'journey.plan'}))


@pytest.mark.parametrize('field,value', [('lane', 'pending_requirements'),
    ('classification', 'invented'), ('permitted_arguments', ('budget_ceiling_sgd',)),
    ('pending_execution_targets', ())])
def test_corrupt_scope_record_cannot_alter_execution(field, value):
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    if field == 'lane':
        value = 'typed_proposal'
    with pytest.raises(TaskCorrectionError, match='CORRUPT_BASE'):
        merge(tools, replace(prepared, **{field: value}), correction(base, changes={'cooking_required': False}))


def test_source_goal_added_during_correction_needs_real_selector_not_schema_permission():
    tools, base = setup()
    prepared = typed(tools, base)
    value = correction(base)
    value['task_context']['goals'].append({'kind': 'source_inspection', 'actor': 'current_user',
        'modality': 'request', 'quote': '请找两个房间', 'listing_ids': [str(uuid4())]})
    with pytest.raises(TaskCorrectionError, match='SOURCE_BINDING'):
        merge(tools, prepared, value)


def test_changed_state_and_actor_report_cannot_reuse_scope():
    tools, base = setup()
    prepared = typed(tools, base)
    tools.state = tools.state.model_copy(update={'revision': tools.state.revision + 1})
    with pytest.raises(TaskCorrectionError, match='STALE_BINDING'):
        merge(tools, prepared, correction(base))


def test_no_effect_correction_cannot_discharge_invalid_pending_group():
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    result = merge(tools, prepared, correction(base))
    assert result.execution_resolution.accepted_action is None
    assert {t.field for t in result.pending_targets} == {'cooking.required'}


@pytest.mark.parametrize('json_schema', [False, True])
def test_shared_structured_compiler_consumes_actual_dynamic_model(json_schema):
    from api.llm.contracts import ModelEndpoint
    from api.llm.structured_messages import (
        JSON_OBJECT_INSTRUCTION,
        prepare_structured_request,
    )
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    endpoint = ModelEndpoint('openai', 'https://offline.invalid', 'fixture', '', None,
        {'json_object': True, 'json_schema': json_schema})
    messages = [{'role': 'system', 'content': 'Original policy.'}, {'role': 'user', 'content': tools.message}]
    before = deepcopy(messages)
    wire_messages, format_ = prepare_structured_request(endpoint, messages=messages,
        response_model=prepared.wire_model, schema_name='task_correction_v1')
    if json_schema:
        assert format_['json_schema']['schema'] == prepared.schema
    else:
        assert wire_messages[0]['content'] == JSON_OBJECT_INSTRUCTION
    assert messages == before


def test_strict_normalized_json_schema_retains_existing_explicit_unsupported_boundary():
    from api.llm.structured_schema import strict_schema
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    for schema, reason in ((TaskUnderstandingV2.model_json_schema(), 'SCHEMA.UNBOUNDED_PROPERTIES_NOT_SUPPORTED'),
            (prepared.schema, 'SCHEMA.NON_DISJOINT_ONE_OF')):
        with pytest.raises(ValueError, match=reason):
            strict_schema(schema)


def test_empty_changes_is_noop_not_pending_completion():
    tools, base = setup(changes={'budget_ceiling_sgd': 1500, 'cooking_required': True}, trip=False)
    prepared, _, _, _ = pending(tools, base)
    result = merge(tools, prepared, correction(base, changes={}))
    assert result.merged_understanding.changes.cooking_required is True
    assert result.execution_resolution.accepted_action is None
    assert result.pending_targets == prepared.pending_execution_targets
