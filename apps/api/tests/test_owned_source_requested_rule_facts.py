"""Known source rules and requested unknowns survive owned-source rendering."""
from copy import deepcopy

import pytest
from test_advisor_ranking import inventory
from test_partial_owned_and_route_closure import ORIGINAL_F1_QUOTE, one_source_scope
from test_rental_source_consultation import add_read
from test_task_purpose_v2_binding import proposal

from api.domain.preferences import ListingFeedbackContext
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.domain.rental_progressive import bind_task_proposal_v2
from api.services.conversation_agent import validate_answer
from api.services.rental_completion import finalize_task_turn
from api.services.rental_owned_comparison import owned_source_comparison
from api.services.rental_source_quotation import source_quotation_spans
from api.services.rental_task_lifecycle import reconcile_goal_scope

MESSAGE = ORIGINAL_F1_QUOTE + '，分别哪些有证据、哪些没写清楚？给出各房源来源和取舍理由，不要把待核实说成符合。'


def rule_tools(description=None):
    tools, key = one_source_scope(MESSAGE)
    row = tools.search_result.listings[0]
    description = description or '普通房900新币/月；只限一人入住；提供单人床及床架。'
    row = row.model_copy(update={'description': description, 'max_occupants': 1,
        'title': '🇨🇳 🇲🇾 🇸🇬 Current Source', 'advisor_evidence': inspect_candidate(
            title='🇨🇳 🇲🇾 🇸🇬 Current Source', description=description, listing_type='room', metadata={})})
    projection = tools.search_result.projection
    tools.search_result = inventory(row).model_copy(update={'projection': projection})
    tools.search_is_partial = True
    tools.observed_listing_ids = {key}
    tools.sources, tools.source_listing_ids, tools.observations = {}, {}, {}
    add_read(tools, row, catalog=projection.catalog_revision)
    tools.decision = lambda r: decision_evidence(r, tools.state, reports=tools.user_reports,
        owner_id=tools.user_id, task_id=tools.task_id, catalog_revision=projection.catalog_revision)
    raw = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison')
    purpose, scope = reconcile_goal_scope(tools, bind_task_proposal_v2(raw, message=MESSAGE))
    owner = {k: getattr(tools.task_state, k) for k in ('owner_id','task_id','message_id','epoch')}
    tools.task_state = tools.task_state.accept_purpose(purpose, message=MESSAGE,
        owned_ids=(str(key),), owned_context=owner, source_scope_ids=scope)
    return tools, row


def test_full_F1_source_question_delivers_known_solo_and_bed_and_explicit_nationality_unknown():
    tools, _row = rule_tools()
    before = deepcopy(tools.state)
    answer, _, completion = finalize_task_turn(tools)
    assert completion['status'] == 'partial' and completion['delivery_rejection'] is None
    assert '只限一人' in answer.reply and '单人床' in answer.reply
    assert '国籍限制尚无单独核实' in answer.reply and '性别限制尚无已核实' in answer.reply
    assert '不能证明独享卧室' in answer.reply and '还缺另一条' in answer.reply
    assert any('只限一人' in q for _, _, q in source_quotation_spans(answer, tools))
    assert tools.state == before and not answer.listing_ids and not answer.travel_references
    validate_answer(answer, tools)
    from api.services.rental_owned_comparison import is_canonical_owned_comparison
    forged = answer.model_copy(update={'reply': answer.reply+'已确认所有国籍都符合。'})
    assert not is_canonical_owned_comparison(forged, tools)
    assert not source_quotation_spans(forged, tools)
    delivered, _, proof = finalize_task_turn(tools, draft=forged)
    assert delivered.reply == answer.reply and proof['delivery_rejection'] is None
    validate_answer(delivered, tools)


def test_other_qualification_and_user_nationality_do_not_fill_source_nationality():
    tools, _ = rule_tools('普通房900新币/月；只限一人入住；只限学生。')
    answer = owned_source_comparison(tools)
    assert '只限学生' in answer.reply
    assert '未明确写出的国籍规定仍待核实' in answer.reply
    assert '职业、学生或其他资格不能补全未明示的国籍条件' in answer.reply
    assert '不限国籍' not in answer.reply and '国籍条件符合' not in answer.reply
    validate_answer(answer, tools)


@pytest.mark.parametrize('mutation', ['foreign_task', 'old_observation', 'inactive', 'old_catalog'])
def test_requested_rule_facts_cannot_borrow_other_source_scope(mutation):
    tools, row = rule_tools()
    handle = next(iter(tools.observations))
    if mutation == 'foreign_task': tools.observations[handle]['binding']['task_id'] = 'foreign'
    elif mutation == 'old_observation': tools.observations[handle]['listing']['observation_id'] = 'old'
    elif mutation == 'inactive': tools.search_result = tools.search_result.model_copy(update={'listings': (row.model_copy(update={'is_active': False}),)})
    else: tools.observations[handle]['catalog_revision'] = 'old'
    assert owned_source_comparison(tools) is None


def test_explicit_inspection_of_rejected_source_keeps_facts_without_restoring_recommendation():
    tools, row = rule_tools()
    tools.state = tools.state.model_copy(update={'consultation': tools.state.consultation.model_copy(update={
        'listing_feedback': ListingFeedbackContext(revision=1, rejected_listing_ids=(row.listing_id,))})})
    from api.domain.preference_identity import state_identity
    tools.search_identity = state_identity(tools.state)
    answer = owned_source_comparison(tools)
    assert answer is not None and '只限一人' in answer.reply
    assert tools.state.consultation.listing_feedback.rejected_listing_ids == (row.listing_id,)
    validate_answer(answer, tools)


def test_overlong_exact_source_rules_are_truthful_zero_claim_partial_not_500_or_clipping():
    from api.domain.rental_candidate_evidence import SourceTagEvidence
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    from api.services.rental_owned_comparison import is_canonical_owned_comparison
    rules = '禁止煮饭 ' + 'source context ' * 420
    tools, row = rule_tools('普通房900新币/月；只限一人入住；'+rules+'。')
    # The actual shared source projector retains this complete contradictory
    # paragraph, not an artificially manufactured canonical decision.
    row = row.model_copy(update={'advisor_evidence': row.advisor_evidence.model_copy(update={
        'source_tags': (SourceTagEvidence(quote='可煮',
            field='normalization_metadata.source_details.tags.0'),)})})
    tools.search_result = tools.search_result.model_copy(update={'listings': (row,)})
    before = deepcopy(tools.state)
    with pytest.raises(AdvicePresentationLimit): owned_source_comparison(tools)
    tools.execute = lambda *a, **k: (_ for _ in ()).throw(AssertionError('No source/provider I/O in finalizer'))
    answer, _, completion = finalize_task_turn(tools)
    assert completion['status'] == 'partial' and not answer.listing_ids and not answer.citations
    assert 'ANSWER.SOURCE_PRESENTATION_LIMIT' in completion['execution_blockers']
    assert tools.state == before and not is_canonical_owned_comparison(answer, tools)
    validate_answer(answer, tools)


def test_explicit_citizenship_source_remains_known_quotation_not_blanket_nationality_unknown():
    tools, row = rule_tools('普通房900新币/月；只限一人入住；仅限中国公民。')
    decision = tools.decision(row)
    assert any(c.topic == 'tenant_qualification' and '中国公民' in c.quote
        for c in decision.conditions), 'Use the actual shared source predicate, not a test-only nationality classifier'
    answer, _, completion = finalize_task_turn(tools)
    assert '中国公民' in answer.reply and '资格条款仅以上述原文明示的引用为准' in answer.reply
    assert '未明确写出的国籍规定仍待核实' in answer.reply
    assert '国籍限制仍待单独核实' not in answer.reply
    assert '国籍限制尚无单独核实' not in answer.reply
    assert any('中国公民' in q for _, _, q in source_quotation_spans(answer, tools))
    assert completion['status'] == 'partial' and completion['delivery_rejection'] is None
    assert not answer.listing_ids and not answer.travel_references
    validate_answer(answer, tools)
