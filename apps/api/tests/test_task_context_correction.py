"""An unaccepted context may be reauthored, never accepted by schema alone."""
import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_task_correction_contract import binding, setup
from test_task_purpose_v2_binding import proposal

from api.services.conversation_transport import (
    TaskUnderstandingRejectionV2,
    TaskUnderstandingV2,
    decode_understanding_v2,
)
from api.services.rental_task_correction import prepare_task_context_correction

MESSAGE = '现在先只看你上一条实际展示的第一套广告，其他房子先不讨论，也不要重新搜索。它的报价到底是整间房给两个人住的月租，还是单人价或床位价？'
QUOTE = '它的报价到底是整间房给两个人住的月租，还是单人价或床位价'


def fixture():
    tools, _ = setup(MESSAGE, trip=False)
    raw = proposal(QUOTE, 'source_inspection', original_text=True)
    raw.update(control='pause', control_quote='也不要重新搜索')
    return tools, TaskUnderstandingV2(task_context=raw, reply='核对第一套原文。')


def prepare(tools, base, classification='TASK.CONTROL_NOT_CURRENT_USER_REQUEST'):
    return prepare_task_context_correction(base, message=tools.message,
        task_state=tools.task_state,
        binding=binding(tools), preference_state=tools.state,
        actor_context=tools.current_renter_actor_binding()['actor_context'],
        classification=classification, preflight_resolution=tools.validated_requirement_resolution,
        allow_commute=True)


def merge(tools, prepared, value):
    from api.services.rental_task_correction import merge_task_correction
    return merge_task_correction(prepared, value, message=tools.message,
        current_binding=prepared.binding, preference_state=tools.state,
        actor_context=tools.current_renter_actor_binding()['actor_context'],
        preflight_resolution=tools.validated_requirement_resolution, task_state=tools.task_state)


def test_actual_restrictive_control_error_keeps_only_server_structural_candidate():
    _, base = fixture()
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(base, message=MESSAGE)
    assert caught.value.typed_base is None  # not a provenance-bound parent
    assert caught.value.context_correction_base is base
    assert caught.value.bound_control is None
    assert caught.value.validation_issues[0]['reason'] == 'TASK.CONTROL_NOT_CURRENT_USER_REQUEST'


def test_compound_context_and_need_failure_declines_optional_lane_without_writes():
    from api.domain.rental_need_changes import RentalNeedChanges
    from api.services.rental_task_correction import TaskCorrectionError
    tools, base = fixture()
    base = base.model_copy(update={'changes': RentalNeedChanges(
        evidence_clauses={'occupants': 0})})
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    with pytest.raises(TaskUnderstandingRejectionV2) as rejected:
        decode_understanding_v2(base, message=MESSAGE)
    assert rejected.value.context_correction_base is base
    with pytest.raises(TaskCorrectionError, match='INVALID_NEED_ARGUMENT'):
        prepare(tools, base)
    assert (tools.state, tools.patch, tools.task_state) == before


def test_invalid_need_delta_retains_only_independently_bound_pause():
    message = '暂停找房。一个人住。'
    raw = proposal('一个人住', 'needs')
    raw.update(control='pause', control_quote='暂停找房')
    base = TaskUnderstandingV2(task_context=raw,
        changes={'evidence_clauses': {'occupants': 1}})
    with pytest.raises(TaskUnderstandingRejectionV2) as rejected:
        decode_understanding_v2(base, message=message)
    assert rejected.value.bound_control.action == 'pause'
    assert rejected.value.typed_base is None
    assert rejected.value.context_correction_base is None
    assert rejected.value.validation_issues[0]['reason'] == 'EVIDENCE_REQUIRES_A_VALUE_IN_THIS_DELTA'


def test_only_context_replaceable_all_other_candidate_fields_immutable_and_zero_write():
    tools, base = fixture()
    before = deepcopy((tools.state, tools.patch, tools.task_state))
    prepared = prepare(tools, base)
    assert set(prepared.wire_model.model_fields) == {'task_context'}
    fixed = base.task_context.model_dump(mode='json', exclude_none=True)
    fixed.update(control='unchanged', control_quote=None)
    result = merge(tools, prepared, {'task_context': fixed})
    assert result.merged_understanding.reply == base.reply
    assert result.merged_understanding.changes == base.changes
    assert (tools.state, tools.patch, tools.task_state) == before
    assert result.merged_understanding.task_context.control == 'unchanged'
    with pytest.raises(ValidationError):
        merge(tools, prepared, {'task_context': fixed, 'changes': {'budget_ceiling_sgd': 999}})
    with pytest.raises(TaskUnderstandingRejectionV2):
        merge(tools, prepared, {'task_context': base.task_context.model_dump(mode='json')})


def test_classification_forgery_and_stale_binding_do_not_grant_correction():
    tools, base = fixture()
    assert prepare(tools, base, 'ARBITRARY') is None
    assert prepare(tools, base, 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST') is None
    prepared = prepare(tools, base)
    with pytest.raises(ValueError, match='STALE_BINDING'):
        from api.services.rental_task_correction import merge_task_correction
        merge_task_correction(prepared, {}, message=MESSAGE,
            current_binding=replace(prepared.binding, epoch=9), preference_state=tools.state,
            actor_context=tools.current_renter_actor_binding()['actor_context'],
            preflight_resolution=tools.validated_requirement_resolution)


def test_new_lane_does_not_make_foreign_request_current():
    tools, base = fixture()
    prepared = prepare(tools, base)
    fixed = proposal('别人的旧请求', 'source_inspection', original_text=True)
    with pytest.raises(TaskUnderstandingRejectionV2):
        merge(tools, prepared, {'task_context': fixed})


@pytest.mark.parametrize('message', [
    '朋友问：“请解释租房押金”。', '不要解释租房押金。', '假如房子允许炒菜，就解释租房押金。',
])
def test_origin_rejections_do_not_mint_new_context_correction(message):
    tools, _ = setup(message, trip=False)
    base = TaskUnderstandingV2(task_context=proposal('解释租房押金', 'factual'))
    with pytest.raises(TaskUnderstandingRejectionV2) as caught:
        decode_understanding_v2(base, message=message)
    assert caught.value.typed_base is None and caught.value.context_correction_base is None
    assert prepare(tools, base, 'TASK.PURPOSE_NOT_CURRENT_USER_REQUEST') is None


@pytest.mark.parametrize('fault', ['nodes', 'inflight', 'reservation', 'purpose', 'foreign'])
def test_preparation_and_merge_require_owned_zero_execution_state(fault):
    from api.domain.rental_progressive import RentalWorkNode
    tools, base = fixture()
    prepared = prepare(tools, base)
    update = {
        'nodes': {'nodes': (RentalWorkNode(node_id='reserved', tool='listings.detail',
            parameters_sha256='a', status='reserved'),)},
        'inflight': {'model_inflight': True},
        'reservation': {'model_token_reservation': 100},
        'purpose': {'purpose': decode_understanding_v2(TaskUnderstandingV2(
            task_context=proposal('请解释租房押金', 'factual')), message='请解释租房押金').purpose},
        'foreign': {'owner_id': 'foreign'},
    }[fault]
    tools.task_state = tools.task_state.model_copy(update=update)
    expected = 'OWNED_BINDING_REQUIRED' if fault == 'foreign' else 'PRIOR_EXECUTION_OR_CONTEXT'
    with pytest.raises(ValueError, match=expected):
        prepare(tools, base)
    with pytest.raises(ValueError, match=expected):
        merge(tools, prepared, {})


def test_owned_checkpoint_roundtrip_and_changed_nodes_refuse_restore():
    from api.services import rental_task_lifecycle as lifecycle
    tools, base = fixture()
    lifecycle.set_task_correction(tools, prepare(tools, base))
    record = lifecycle.task_correction_checkpoint(tools)
    lifecycle.set_task_correction(tools, None)
    lifecycle.restore_task_correction(tools, record)
    assert tools._task_correction.lane == 'task_context'
    damaged = deepcopy(record)
    damaged['metadata']['schema_sha256'] = 'wrong'
    with pytest.raises(ValueError, match='STALE_BINDING'):
        lifecycle.restore_task_correction(tools, damaged)


def test_source_scope_correction_still_does_not_accept_source_ids():
    tools, base = fixture()
    raw = base.task_context.model_dump(mode='json', exclude_none=True)
    raw.update(control='unchanged', control_quote=None)
    base = TaskUnderstandingV2(task_context=raw)
    prepared = prepare(tools, base, 'TASK.SOURCE_SCOPE_NOT_BOUND')
    assert prepared is not None
    result = merge(tools, prepared, {'task_context': raw})
    # No scope acceptance/tool execution is performed by this pure adapter.
    assert result.merged_understanding.task_context == base.task_context
    assert tools.task_state.purpose is None and not tools.task_state.nodes


def test_correction_cannot_add_discovery_resume_or_cross_changed_pause():
    tools, base = fixture()
    prepared = prepare(tools, base)
    expanded = base.task_context.model_dump(mode='json', exclude_none=True)
    expanded.update(control='unchanged', control_quote=None)
    expanded['goals'] = proposal(QUOTE, 'personal_comparison')['goals']
    with pytest.raises(ValueError, match='SCOPE_EXPANSION'):
        merge(tools, prepared, {'task_context': expanded})
    expanded = base.task_context.model_dump(mode='json', exclude_none=True)
    expanded.update(control='resume', control_quote='也不要重新搜索')
    with pytest.raises(ValueError, match='SCOPE_EXPANSION'):
        merge(tools, prepared, {'task_context': expanded})
    tools.task_state = tools.task_state.model_copy(update={'search_paused': True})
    with pytest.raises(ValueError, match='STALE_BINDING'):
        merge(tools, prepared, {})


def test_successful_current_pause_survives_structural_context_recovery():
    from api.services import rental_task_lifecycle as lifecycle
    message = '请暂停搜索。朋友问：“请查押金”。请解释租房押金。'
    tools, _ = setup(message, trip=False)
    raw = proposal('请解释租房押金', 'factual')
    raw.update(control='pause', control_quote='请暂停搜索')
    first = decode_understanding_v2(TaskUnderstandingV2(task_context=raw), message=message)
    assert lifecycle.apply_independent_pause(tools, first.bound_control)
    # A separate rejected proposal does not turn the success into permission.
    raw['control_quote'] = '请解释租房押金'
    base = TaskUnderstandingV2(task_context=raw)
    prepared = prepare(tools, base)
    assert prepared is not None
    fixed = proposal('请解释租房押金', 'factual')
    fixed.update(control='unchanged')
    result = merge(tools, prepared, {'task_context': fixed})
    step = decode_understanding_v2(result.merged_understanding, message=message)
    accepted = tools.task_state.accept_purpose(step.purpose, message=message,
        owned_ids=(), owned_context=prepared.binding.owned_context, source_scope_ids=())
    assert accepted.search_paused and accepted.accepted_control.action == 'pause'


@pytest.mark.parametrize('extra', [False, True])
def test_native_correction_envelope_obeys_same_scope_and_full_decoder(extra):
    from api.llm.contracts import LLMRuntimeError
    from api.services.conversation_transport import native_task_correction_v2
    tools, base = fixture()
    prepared = prepare(tools, base)
    fixed = base.task_context.model_dump(mode='json', exclude_none=True)
    fixed.update(control='unchanged', control_quote=None)
    value = {'task_context': fixed}
    if extra:
        value['changes'] = {'budget_ceiling_sgd': 999}
    generation = SimpleNamespace(content=json.dumps({'tool_calls': [{'id': 'correction',
        'function': {'name': 'understand_task', 'arguments': json.dumps(value)}}]}))
    kwargs = dict(prepared=prepared, current_binding=prepared.binding, message=MESSAGE,
        preference_state=tools.state, task_state=tools.task_state,
        preflight_resolution=tools.validated_requirement_resolution,
        **tools.current_renter_actor_binding())
    if extra:
        with pytest.raises(LLMRuntimeError):
            native_task_correction_v2(generation, **kwargs)
    else:
        step, _, ids = native_task_correction_v2(generation, **kwargs)
        assert ids == ['correction'] and not step.calls
        assert step.purpose.goals[0].kind == 'source_inspection'
    assert tools.task_state.purpose is None and not tools.task_state.nodes
