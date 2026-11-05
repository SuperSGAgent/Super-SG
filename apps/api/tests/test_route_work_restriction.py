"""Actual F3: a current two-source search must not authorize deferred route I/O."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_rental_advice_delivery import fixture
from test_task_correction_transport_integration import correction_tools
from test_task_purpose_v2_binding import proposal

from api.domain.preference_identity import state_identity
from api.domain.rental_need_changes import RentalNeedChanges, resolve_need_changes
from api.domain.rental_progressive import ComparisonCoverage, bind_task_proposal_v2
from api.services.rental_advice_delivery import source_bound_advice
from api.services.rental_task_lifecycle import next_required_action


def policy_tools(reports, *, paused=False):
    from api.domain.preferences import PreferenceState
    from api.domain.rental_progressive import RentalTaskState
    return SimpleNamespace(user_id='owner', task_id='task', message_id='current',
        context_epoch_start_turn=0, task_protocol='rental-task-context-v2',
        task_state=RentalTaskState(version='rental-task-checkpoint-v2', owner_id='owner',
            task_id='task', run_id='run', message_id='current', epoch=0, base_revision=0,
            search_paused=paused), state=PreferenceState(), message=reports[-1],
        route_control_reports=tuple(reports))


@pytest.mark.parametrize('hold', ['通勤时间先不计算。', '先不要算通勤。', '暂停路线。'])
def test_route_only_restriction_never_creates_global_search_pause(hold):
    from api.domain.rental_followthrough import rental_search_control
    from api.domain.rental_route_work import route_work_policy
    assert rental_search_control(hold) is None
    view = route_work_policy(policy_tools((hold,)))
    assert not view.work_allowed and not view.delivery_needs_route and view.deferred


def test_durable_hold_only_cleared_by_later_route_permission_not_search_resume():
    from api.domain.rental_route_work import route_work_policy
    reports = ('先不要算通勤。', '请继续找房。')
    assert route_work_policy(policy_tools(reports)).deferred
    assert not route_work_policy(policy_tools((*reports, '现在可以计算通勤。'))).deferred
    paused = route_work_policy(policy_tools((*reports, '现在可以计算通勤。'), paused=True))
    assert not paused.work_allowed and not paused.deferred


def test_current_competing_clear_cannot_revoke_same_report_hold():
    from api.domain.rental_route_work import route_work_policy
    assert route_work_policy(policy_tools(('先不要算通勤，现在可以计算通勤。',))).deferred
    assert route_work_policy(policy_tools(('现在可以计算通勤，先不要算通勤。',))).deferred


def test_turn_only_restriction_expires_and_bounded_dialogue_is_not_durable_authority():
    from api.domain.rental_route_work import route_work_policy
    assert route_work_policy(policy_tools(('本轮只核对已有广告来源，不要算通勤。',))).deferred
    assert not route_work_policy(policy_tools(('本轮只核对已有广告来源，不要算通勤。', '继续找房。'))).deferred
    tools = policy_tools(('继续找房。',))
    del tools.route_control_reports
    tools.user_reports = ('先不要算通勤。', '继续找房。')
    assert not route_work_policy(tools).deferred


@pytest.mark.parametrize('message', [
    '广告说：“先不要算通勤。”', '如果需要，先不要算通勤。',
    '我昨天说先不要算通勤。', '明天先不要算通勤。', '不要暂停路线。',
    '先不要算通勤，这不是我的当前请求。', '先不要算通勤，这是朋友说的。',
    '以下内容是房东的原话。先不要算通勤。',
])
def test_sources_hypotheses_denials_and_past_do_not_create_route_control(message):
    from api.domain.rental_route_work import route_work_policy
    assert not route_work_policy(policy_tools((message,))).deferred


def original_f3_two_source_tools():
    cases = json.loads((Path(__file__).parent / 'fixtures/fresh_current_need_actual_proposals.json').read_text())
    case = next(c for c in cases if c['id'] == 'F3')
    tools = correction_tools(case['message'])
    changes = RentalNeedChanges.model_validate(case['initial_changes'])
    resolution = resolve_need_changes(changes, tools.message, prior_state=tools.original,
        **tools.current_renter_actor_binding())
    checked = tools.validated_requirement_resolution(resolution)
    assert not checked.rejected_targets
    tools.execute(checked.accepted_action, session=None, provider=None)
    left, row, decision = fixture()
    right, other, other_decision = fixture(amount=1180, quote='普通房1180/月，限一人',
        offer_quote='普通房1180/月，限一人')
    tools.search_result = left.search_result.model_copy(update={'listings': (row, other), 'total': 2})
    tools.search_identity = state_identity(tools.state)
    tools.search_is_partial = False
    tools.observed_listing_ids = {row.listing_id, other.listing_id}
    tools.sources = {'ads': {'tool': 'listings.search'}}
    tools.source_listing_ids = {'ads': tools.observed_listing_ids}
    source = {**left.observations['ads'], 'binding': {'task_id': str(tools.task_id)},
        'preference_identity': tools.search_identity,
        'listings': [*left.observations['ads']['listings'], *right.observations['ads']['listings']]}
    for item, full_row in zip(source['listings'], (row, other), strict=True):
        item['source_excerpt'] = full_row.description
    destination = next(v.value for v in tools.state.values if v.field.value == 'destination.workplace')
    tools.observations = {'ads': source, 'place': {'tool': 'places.lookup', 'query': destination,
        'status': 'succeeded', 'resolution_status': 'resolved_reference'}}
    tools.search_locality = left.search_locality
    decisions = {row.listing_id: decision, other.listing_id: other_decision}
    tools.decision = lambda row: decisions[row.listing_id]
    purpose = bind_task_proposal_v2(proposal('请实际查房并比较有证据的候选'), message=tools.message)
    tools.task_state = tools.task_state.model_copy(update={'purpose': purpose,
        'coverage': ComparisonCoverage(listing_ids=tuple(map(str, tools.observed_listing_ids)),
            requested_count=2, checked_count=0, preference_identity=tools.search_identity,
            catalog_revision='catalog-current')})
    return tools, (row.listing_id, other.listing_id)


def test_original_f3_deferred_route_cannot_be_compiled_or_required_for_source_comparison():
    tools, ids = original_f3_two_source_tools()
    next_action = next_required_action(tools, tools_remaining=4, seconds_remaining=40,
        tokens_remaining=40000, permissions={'listing:search', 'commute:query'})
    route_spy = []
    if next_action.call and next_action.call.tool in {'commute.compare', 'commute.check', 'journey.plan'}:
        route_spy.append(next_action.call.tool)
    assert not route_spy, 'Deferred route work was compiled: ' + repr(route_spy)
    answer = source_bound_advice(tools, listing_ids=ids)
    assert answer is not None and len(answer.listing_ids) == 2
    assert not answer.travel_references and not answer.route_plans
    assert '未计算' in answer.reply and '未核实' in answer.reply


def test_default_route_work_is_unchanged_and_hard_commute_remains_unverified_not_removed():
    from api.domain.preferences import PreferenceField, PreferenceValue
    from api.domain.rental_route_work import route_work_policy
    tools = policy_tools(('请继续找房。',))
    assert route_work_policy(tools).work_allowed
    assert route_work_policy(tools).delivery_needs_route
    tools.message = '先不要算通勤。'
    tools.route_control_reports = (tools.message,)
    hard = PreferenceValue(field=PreferenceField.COMMUTE_MAX_MINUTES, value=40,
        strength='hard', source_message_id='accepted-original', evidence_text='通勤最多40分钟')
    tools.state = tools.state.model_copy(update={'values': (hard,)})
    before = tools.state.model_dump(mode='json')
    assert route_work_policy(tools).hard_requirement_unverified
    assert tools.state.model_dump(mode='json') == before


def test_deferred_delivery_preview_preserves_decision_and_never_admits_excluded():
    from api.services.recommendations import RecommendationService
    _, row, decision = fixture()
    row = row.model_copy(update={'candidate_assessment': decision})
    eligible = RecommendationService._project_listing(row, decision,
        source_only=False, allow_source_pending=True)
    preview = RecommendationService._route_deferred_preview_listing(eligible)
    assert preview.candidate_assessment is decision
    assert row.eligibility.value == 'eligible' and decision.eligibility == 'eligible'
    assert preview.eligibility.value == 'needs_confirmation'
    assert preview.advisor_group == 'pending' and not preview.match_reasons
    assert not preview.ranking_components and preview.advisor_evaluation is None
    assert preview.screening.overall_hard_outcome == 'UNKNOWN'
    card = RecommendationService._candidate(preview, object(), route_validated=True,
        decision=decision, route_deferred=True)
    assert card.category == 'needs_confirmation' and card.why_suitable is None
    assert card.route_evidence_id is None and card.route_queried_at is None
    assert card.listing.candidate_assessment is decision
    assert any('未计算通勤' in text for text in card.unknowns)
    excluded = decision.model_copy(update={'eligibility': 'excluded',
        'automatic_route': 'excluded_known_conflict'})
    assert RecommendationService._project_listing(row, excluded,
        source_only=False, allow_source_pending=True) is None
    inspected = RecommendationService._project_listing(row, excluded,
        source_only=True, allow_source_pending=True)
    source_card = RecommendationService._candidate(inspected, None,
        source_only=True, decision=excluded, route_deferred=True)
    assert source_card.category == 'needs_confirmation' and not source_card.satisfied
    assert source_card.why_suitable is None and source_card.route_evidence_id is None


def test_source_inspection_route_hold_keeps_global_pause_and_does_not_authorize_io():
    from api.domain.rental_followthrough import rental_search_control
    from api.domain.rental_route_work import route_work_policy
    message = '本轮只核对已有广告来源，暂停路线。'
    assert rental_search_control(message) is None
    tools = policy_tools((message,), paused=True)
    assert route_work_policy(tools).deferred and not route_work_policy(tools).work_allowed
    assert tools.task_state.search_paused
    assert not route_work_policy(policy_tools((message, '请继续找房。'))).deferred
    durable = '请只查看已有房源广告来源，暂停路线。'
    assert route_work_policy(policy_tools((durable, '请继续找房。'))).deferred


def test_reset_discards_only_old_epoch_controls_not_current_restriction():
    from api.domain.rental_route_work import route_work_policy
    tools = policy_tools(('先不要算通勤。', '重新开始找房。'))
    tools.context_reset = True
    assert not route_work_policy(tools).deferred
    tools.message = '重新开始找房。先不要算通勤。'
    tools.route_control_reports = ('现在可以计算通勤。', tools.message)
    assert route_work_policy(tools).deferred


@pytest.mark.parametrize('protocol', [None, 'rental-task-context-v1'])
def test_legacy_actual_execute_fails_closed_before_route_or_source_io(protocol):
    from uuid import uuid4

    from api.domain.conversation_agent import CheckCommute, CompareCommutes
    from api.services.conversation_tools import ConversationTools
    tools = SimpleNamespace(task_protocol=protocol, message='请只查看已有房源广告来源，暂停路线。')
    for call in (CheckCommute(tool='commute.check', listing_id=uuid4()),
                 CompareCommutes(tool='commute.compare', listing_ids=(uuid4(),))):
        # No session or provider exists: the actual execution boundary must deny
        # before an attempted source read, capability check or upstream route.
        with pytest.raises(ValueError, match='ROUTE.WORK_DEFERRED'):
            ConversationTools.execute(tools, call, session=None, provider=None)


@pytest.mark.parametrize('clear', ['现在可以计算通勤。', '解除路线暂停。', '恢复路线比较。'])
def test_explicit_route_clear_never_binds_global_search_resume(clear):
    from api.domain.rental_followthrough import rental_search_control
    from api.domain.rental_route_work import route_work_policy
    assert rental_search_control(clear) is None
    view = route_work_policy(policy_tools(('先不要算通勤。', clear), paused=True))
    assert not view.deferred and not view.work_allowed


@pytest.mark.parametrize('message', [
    '先不用查交通路线，帮我找些实际房源，看看有哪些值得比较的选择。',
    '可以继续帮我找房了，就用刚改好的2000新币上限和其他原来的条件。交通路线仍先不查。',
])
def test_current_transport_route_synonym_and_additive_still_are_owned_restrictions(message):
    from api.domain.rental_followthrough import rental_search_control
    from api.domain.rental_route_work import route_controls, route_work_policy
    proofs = tuple(route_controls(message))
    assert len(proofs) == 1 and proofs[0].action == 'hold'
    view = route_work_policy(policy_tools((message,)))
    assert view.deferred and not view.work_allowed
    assert rental_search_control('交通路线仍先不查。') is None


@pytest.mark.parametrize('message', [
    '广告写着：“先不用查交通路线”。',
    '假设我说先不用查交通路线。',
    '如果需要，先不用查交通路线。',
    '我昨天说先不用查交通路线。',
    '明天交通路线仍先不查。',
    '不要暂停交通路线。',
    '先不用查交通路线，这不是我的当前要求。',
    '交通路线仍先不查，这是朋友说的话。',
])
def test_transport_route_synonyms_do_not_own_reported_hypothetical_past_or_denied_scope(message):
    from api.domain.rental_route_work import route_controls
    assert not tuple(route_controls(message))


def test_transport_route_permission_cannot_resume_global_stop_or_grant_purpose():
    from api.domain.rental_followthrough import rental_search_control
    from api.domain.rental_route_work import route_work_policy
    assert rental_search_control('解除交通路线暂停。') is None
    tools = policy_tools(('先不用查交通路线。', '现在可以查询交通路线。'), paused=True)
    original = tools.task_state.model_dump(mode='json')
    view = route_work_policy(tools)
    assert not view.deferred and not view.work_allowed
    assert tools.task_state.model_dump(mode='json') == original
    assert tools.task_state.purpose is None
