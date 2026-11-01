"""Current owned composition, not source quotation or property permission."""
import pytest

from api.domain.cooking_need import cooking_requirement_evidence
from api.domain.preferences import PreferenceState
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.rental_user_choices import project_user_choices


@pytest.mark.parametrize('message', [
    '接受屋主同住，不抽烟不养宠物，不煮饭不带访客。',
    '能和屋主住，不抽烟、不养宠物、不煮饭也不带访客。',
    '我不养宠物也不带访客，也不煮饭。',
])
def test_owned_compound_habits_keep_exact_occurrences_and_non_property_roles(message):
    facts = {fact.topic: fact for fact in project_user_choices((message,))}
    assert facts['pets'].value == 'no_pets'
    assert facts['visitors'].value == 'not_required'
    assert facts['cooking'].value == 'none'
    for fact in facts.values():
        assert message[slice(*fact.span)] == fact.quote
        assert fact.authority == 'owned_user_report_not_property_fact'
    action = RentalNeedChanges(pets='不养宠物', cooking_required=False,
        visitors_policy='not_required').to_action(message)
    assert {op.f.value: op.v for op in action.operations} == {
        'household.pets': 'none', 'cooking.required': False, 'policy.visitors': 'not_required'}


@pytest.mark.parametrize('message', [
    '屋主说不抽烟不养宠物，不煮饭不带访客。',
    '广告写接受屋主同住，不养宠物也不带访客。',
    '如果我不养宠物不煮饭不带访客呢？',
    '“我不养宠物不煮饭不带访客”',
    '我不是说不养宠物不煮饭不带访客。',
    '接受屋主同住，屋主说不养宠物也不带访客。',
])
def test_composition_does_not_clip_reported_conditional_quoted_or_denied_scope(message):
    assert not {f.topic for f in project_user_choices((message,))} & {'pets', 'visitors', 'cooking'}
    assert not cooking_requirement_evidence(message)


def test_unknown_suffix_is_not_dropped_to_create_an_owned_habit():
    assert not any(f.topic == 'pets' for f in project_user_choices(('不养宠物是广告的要求',)))


def test_independent_current_budget_party_survives_rejected_unrelated_cooking_group():
    from api.domain.rental_need_changes import resolve_need_changes
    message = '我们夫妻两人，房租最多1800。广告写可以做饭。'
    changes = RentalNeedChanges(occupants=2, budget_ceiling_sgd=1800, cooking_required=True,
        evidence_clauses={'occupants': 0, 'budget_ceiling_sgd': 1, 'cooking_required': 2})
    result = resolve_need_changes(changes, message, prior_state=PreferenceState())
    assert {op.f.value: op.v for op in result.accepted_action.operations} == {
        'household.occupants': 2, 'budget.max_monthly_sgd': 1800}
    assert {(target.field, target.action) for target in result.rejected_targets} == {('cooking.required', 'set')}
    rejected, = [g for g in result.groups if g.issues]
    assert rejected.action is None and rejected.key == 'cooking'
    assert all('v' not in issue for issue in result.issues)


def test_related_cooking_alias_group_does_not_partially_cancel_permission():
    from api.domain.rental_need_changes import resolve_need_changes
    result = resolve_need_changes(RentalNeedChanges(cooking_required=False, cooking_minimum='normal'),
        '不需要做饭', prior_state=PreferenceState())
    assert result.accepted_action is None
    assert {target.field for target in result.rejected_targets} == {'cooking.required'}


def test_global_recovery_failure_never_yields_an_independent_subset():
    from api.domain.rental_need_changes import resolve_need_changes
    with pytest.raises(ValueError):
        resolve_need_changes(RentalNeedChanges(occupants=2, recover_source_message_id='foreign',
            recovery_confirmation_quote='继续'), '我们两人，继续', prior_state=PreferenceState())


def test_partial_resolution_is_rechecked_by_same_writer_and_rejected_value_never_adopted():
    from api.domain.conversation_agent import ConversationContext
    from api.domain.rental_need_changes import resolve_need_changes
    from api.services.conversation_tools import ConversationTools
    message = '我们夫妻两人，房租最多1800。广告写可以做饭。'
    changes = RentalNeedChanges(occupants=2, budget_ceiling_sgd=1800, cooking_required=True,
        evidence_clauses={'occupants': 0, 'budget_ceiling_sgd': 1, 'cooking_required': 2})
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='current')
    resolution = tools.validated_requirement_resolution(resolve_need_changes(changes, message,
        prior_state=tools.state))
    assert {target.field for target in resolution.rejected_targets} == {'cooking.required'}
    assert not tools.state.values  # preflight never mutates UserTask/draft
    assert tools.execute(resolution.accepted_action)['status'] == 'staged_not_committed'
    assert {v.field.value: v.value for v in tools.state.values} == {
        'budget.max_monthly_sgd': 1800, 'household.occupants': 2}


def test_real_current_habit_compound_reaches_existing_writer_without_property_prohibition():
    from api.domain.conversation_agent import ConversationContext
    from api.services.conversation_tools import ConversationTools
    message = '接受屋主同住，不抽烟不养宠物，不煮饭不带访客。'
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='habits')
    tools.execute(RentalNeedChanges(pets='不养宠物', cooking_required=False,
        visitors_policy='not_required').to_action(message))
    assert {v.field.value: v.value for v in tools.state.values} == {
        'household.pets': 'none', 'cooking.required': False, 'policy.visitors': 'not_required'}


def test_writer_rejects_related_party_budget_group_atomically_without_mutation():
    from api.domain.conversation_agent import ConversationContext
    from api.domain.rental_need_changes import resolve_need_changes
    from api.services.conversation_tools import ConversationTools
    message = '我一人，房租最多1800。'
    changes = RentalNeedChanges(occupants=2, budget_ceiling_sgd=1800,
        evidence_clauses={'occupants': 0, 'budget_ceiling_sgd': 1})
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='bad-party')
    resolution = tools.validated_requirement_resolution(resolve_need_changes(changes, message,
        prior_state=tools.state))
    assert resolution.accepted_action is None
    assert {t.field for t in resolution.rejected_targets} == {'household.occupants', 'budget.max_monthly_sgd'}
    assert tools.state == PreferenceState()


def test_orphan_modifier_remains_unknown_obligation_not_silently_empty_success():
    from api.domain.rental_need_changes import resolve_need_changes
    result = resolve_need_changes(RentalNeedChanges(soft_fields=('cooking_required',)), '不需要做饭')
    assert result.accepted_action is None
    assert {(t.field, t.action) for t in result.rejected_targets} == {('unknown', 'unknown')}


def test_actual_compact_decoder_exposes_only_accepted_subset_and_server_only_metadata():
    from pydantic import ValidationError
    from test_task_purpose_v2_binding import proposal

    from api.services.conversation_transport import (
        TaskUnderstandingV2,
        decode_understanding_v2,
    )
    message = '我们夫妻两人，房租最多1800。广告写可以做饭。请帮我找两个房间。'
    raw = {'task_context': proposal('请帮我找两个房间'), 'changes': {
        'occupants': 2, 'budget_ceiling_sgd': 1800, 'cooking_required': True,
        'evidence_clauses': {'occupants': 0, 'budget_ceiling_sgd': 1, 'cooking_required': 2}}}
    step = decode_understanding_v2(raw, message=message, preference_state=PreferenceState())
    action, = step.calls
    assert {op.f.value for op in action.operations} == {'household.occupants', 'budget.max_monthly_sgd'}
    assert {t.field for t in step.need_resolution.rejected_targets} == {'cooking.required'}
    assert step.bound_control is None
    for field in ('need_resolution', 'bound_control', 'action', 'calls'):
        with pytest.raises(ValidationError):
            TaskUnderstandingV2.model_validate({**raw, field: {'accepted': True}})


@pytest.mark.parametrize('message,pet_clause,habit_clause', [
    ('补充完整：房租最多1500，杂费另列。我是马来西亚华人女生，做行政，持EP；要独用普通房，能和屋主住，不抽烟、不养宠物、不煮饭也不带访客。先用Kent Ridge地铁站作参考终点，按11月3日早上8点出发。请给两项有依据的选择。', 7, 7),
    ('现在先按我一人、房租1300以内，水电杂费另列；服务业EP，独用房间，接受屋主同住，不抽烟不养宠物，不煮饭不带访客。目的地先用one-north地铁站，不代表公司门口。以11月3日早上8点15分出发作参考，先看有依据的线索。', 5, 6),
])
def test_original_natural_a3_b3_habit_occurrences_reach_same_writer(message, pet_clause, habit_clause):
    from api.domain.conversation_agent import ConversationContext
    from api.services.conversation_tools import ConversationTools
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message=message, message_id='original-habit-occurrences')
    action = RentalNeedChanges(pets='不养宠物', cooking_required=False,
        visitors_policy='not_required', evidence_clauses={
            'pets': pet_clause, 'cooking_required': habit_clause,
            'visitors_policy': habit_clause}).to_action(message)
    tools.execute(action)
    assert {v.field.value: v.value for v in tools.state.values} == {
        'household.pets': 'none', 'cooking.required': False, 'policy.visitors': 'not_required'}


def test_bound_pause_metadata_survives_goal_rejection_without_accepting_goal_or_changes():
    from types import SimpleNamespace

    from test_task_purpose_v2_binding import proposal

    from api.services.conversation_transport import (
        TASK_CONTEXT_VERSION_V2,
        TaskUnderstandingRejectionV2,
        TaskUnderstandingV2,
        json_step,
    )
    raw = proposal('not present', 'personal_comparison')
    raw.update(control='pause', control_quote='先别找房')
    value = TaskUnderstandingV2(task_context=raw, changes={'budget_ceiling_sgd': 1800})
    observed = object()
    with pytest.raises(TaskUnderstandingRejectionV2) as exc:
        json_step(SimpleNamespace(value=value, generation=observed),
            message='先别找房。看这条广告原文。', task_context=TASK_CONTEXT_VERSION_V2)
    assert exc.value.generation is observed
    assert exc.value.bound_control.action == 'pause'
    assert exc.value.bound_control.span == (0, 4)
    assert exc.value.validation_issues[0]['reason'] == 'TASK.PURPOSE_QUOTE_NOT_FOUND'


def test_optional_place_preserves_existing_bounded_arguments_not_new_authority():
    from pydantic import ValidationError
    from test_task_purpose_v2_binding import proposal

    from api.domain.conversation_agent import LookupPlace
    from api.services.conversation_transport import (
        TaskUnderstandingV2,
        decode_understanding_v2,
    )
    message = '请帮我找两个房间。'
    raw = {'task_context': proposal(message), 'place': {'tool': 'places.lookup',
        'query': 'UTown Stephen Riady', 'search_queries': ['Stephen Riady Centre NUS']}}
    step = decode_understanding_v2(raw, message=message)
    lookup, = step.calls
    assert isinstance(lookup, LookupPlace) and lookup.query == 'UTown Stephen Riady'
    assert lookup.search_queries == ('Stephen Riady Centre NUS',)
    assert step.need_resolution is None  # a lookup proposal never adopts a need
    for bad in ({'coordinates': [1, 2]}, {'search_queries': ['a', 'b', 'c']}):
        with pytest.raises(ValidationError):
            TaskUnderstandingV2.model_validate({**raw, 'place': {**raw['place'], **bad}})
