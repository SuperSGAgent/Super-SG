"""Current evidence syntax and V2 wire authority, without replacing the writer."""
import json
from pathlib import Path

import pytest
from test_task_correction_contract import setup

from api.domain.rental_followthrough import (
    current_response_occurrence,
    denied_task_execution_occurrence,
)
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.services.conversation_transport import (
    TaskUnderstandingV2,
    decode_understanding_v2,
    native_tool_specs,
)


@pytest.mark.parametrize('message,accepted', [
    ('只有我入住。', True), ('仅我本人居住。', True), ('只有我和朋友入住。', False),
    ('不是只有我入住。', False), ('假设只有我入住。', False), ('房东说只有我入住。', False),
    ('只有我看房。', False), ('只有我的房间。', False),
])
def test_exclusive_residence_is_a_count_not_a_bare_speaker(message, accepted):
    tools, _ = setup(message, trip=False)
    result = tools.validated_requirement_resolution(resolve_need_changes(
        RentalNeedChanges(occupants=1, evidence_clauses={'occupants': 0}), message,
        prior_state=tools.state, **tools.current_renter_actor_binding()))
    assert bool(result.accepted_action and result.accepted_action.operations) == accepted


@pytest.mark.parametrize('message,accepted', [
    ('我无宠物无访客。', True), ('无宠物无访客。', True),
    ('如果无宠物无访客。', False), ('广告要求无宠物无访客。', False),
    ('房东说无宠物无访客。', False), ('不是无宠物无访客。', False),
])
def test_closed_negative_predicates_keep_whole_original_ownership(message, accepted):
    tools, _ = setup(message, trip=False)
    result = tools.validated_requirement_resolution(resolve_need_changes(
        RentalNeedChanges(pets='无宠物', visitors_policy='not_required',
            evidence_clauses={'pets': 0, 'visitors_policy': 0}), message,
        prior_state=tools.state, **tools.current_renter_actor_binding()))
    assert (not result.issues) == accepted


@pytest.mark.parametrize('quote', ['也解释月租与入住首笔支出的区别', '请分别解释月租和押金',
    '请特别说明费用', '请识别广告费用类别'])
def test_nominal_bie_character_is_not_a_prohibition(quote):
    message = '请根据广告已知信息比较，' + quote + '，未知费用不要估计。'
    span = (message.index(quote), message.index(quote) + len(quote))
    assert not denied_task_execution_occurrence(message, span)
    assert current_response_occurrence(message, quote, span) is not None


@pytest.mark.parametrize('quote', ['别解释费用区别', '请别区分月租和押金', '别比较广告', '先别恢复搜索'])
def test_real_prohibition_retains_its_full_scope(quote):
    assert denied_task_execution_occurrence(quote, (0, len(quote)))


def test_v2_wire_has_one_control_owner_but_old_proposals_remain_readable():
    legacy = {'save_only_quote', 'resume_search_quote', 'response_request_quote'}
    schema = TaskUnderstandingV2.model_json_schema()
    assert legacy.isdisjoint(schema['$defs']['RentalNeedChanges']['properties'])
    specs = native_tool_specs(task_context='rental-task-context-v2', allow_commute=True)
    assert all(name not in json.dumps(specs) for name in legacy)
    old = TaskUnderstandingV2.model_validate({'changes': {'save_only_quote': '只保存预算'}})
    assert old.changes.save_only_quote == '只保存预算'


def test_legacy_control_cannot_turn_independent_v2_need_errors_into_global_failure():
    message = '请保存预算2200新币。不要访客不是我的需求。'
    value = {'task_context': {'version': 'rental-task-context-v2', 'goals': [
        {'kind': 'needs', 'actor': 'current_user', 'modality': 'request', 'quote': '请保存预算2200新币'}]},
        'changes': {'budget_ceiling_sgd': 2200, 'visitors_policy': 'not_required',
            'resume_search_quote': '请恢复搜索'}}
    result = decode_understanding_v2(value, message=message)
    assert result.purpose.control == 'unchanged'
    assert result.bound_control is None
    assert result.need_resolution.accepted_action is not None
    assert result.need_resolution.accepted_action.resume_search_quote is None
    assert result.need_resolution.rejected_targets
    assert result.original_typed_base.changes.resume_search_quote is None


def test_original_s_current_goals_and_actual_count_are_accepted_without_rewriting():
    records = json.loads((Path(__file__).parent / 'fixtures/original_D4_current_evidence_failures.json').read_text())
    from api.domain.rental_progressive import bind_task_proposal_v2
    for record in records['turns'][:2]:
        value = TaskUnderstandingV2.model_validate(record['original_proposals'][0]['visible_arguments'])
        bind_task_proposal_v2(value.task_context, message=record['message'])
        tools, _ = setup(record['message'], trip=False)
        result = tools.validated_requirement_resolution(resolve_need_changes(value.changes, record['message'],
            prior_state=tools.state, **tools.current_renter_actor_binding()))
        assert not result.issues


@pytest.mark.parametrize('operator', ['不必', '不用', '不需要', '无需', '无须', '不须'])
def test_negative_necessity_is_route_hold_not_permission(operator):
    from api.domain.rental_route_work import route_controls
    message = '请按广告比较，' + operator + '计算通勤。'
    assert [p.action for p in route_controls(message)] == ['hold']
    for carrier in ('如果', '房东说', '例如'):
        assert not tuple(route_controls(carrier + operator + '计算通勤。'))


def test_disclosed_scope_cannot_borrow_unknown_filters_or_hidden_ids():
    from api.services.rental_source_consultation import literal_source_ids
    ordered = ('a', 'b', 'c')
    assert literal_source_ids('只核对这次实际看到的广告：哪些费用明确写了？', ordered, ()) == ordered
    assert literal_source_ids('只核对这次实际看到的便宜广告：哪些费用明确写了？', ordered, ()) == ()
    assert literal_source_ids('只核对未提及的广告', ordered, ()) == ()
