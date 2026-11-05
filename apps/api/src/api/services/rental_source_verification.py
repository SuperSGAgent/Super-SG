"""Current source-verification preview, never candidate admission or consent.

The accepted personal comparison already permits inspecting its own discovered
sources. This readview presents only qualified offer facts while the unchanged
canonical decision still withholds personal fit. Index hints alone grant no card.
"""
from dataclasses import dataclass, replace

from api.domain.conversation_agent import AgentStep
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.rental_decision import qualified_price_for


@dataclass(frozen=True)
class SourceVerificationProjection:
    owner_id: str
    task_id: str
    run_id: str
    preference_identity: str
    catalog_revision: str
    answer: AgentStep
    mode: str = 'source_verification'


def pending_comparable(row, decision, *, mode='source_verification'):
    """A display restriction over the existing decision, not a new assessment."""
    allowed = (decision.eligibility == 'needs_clarification'
        and any(c.outcome == 'needs_source' for c in decision.conditions))
    if mode == 'user_clarification':
        allowed = decision.eligibility == 'needs_clarification' and any(
            c.outcome == 'needs_user' for c in decision.conditions)
    if mode == 'route_incomplete':
        allowed = decision.eligibility == 'eligible'
    return (allowed and mode in {'source_verification', 'route_incomplete', 'user_clarification'}
        and decision.automatic_route != 'excluded_known_conflict'
        and all(c.outcome in ({'pass', 'needs_source', 'needs_user'} if mode == 'user_clarification'
            else {'pass', 'needs_source'}) for c in decision.conditions)
        and decision.price_status == 'comparable'
        and qualified_price_for(row, decision=decision) is not None)


def terminal_route_failure(tools):
    """All-unavailable fallback, not a batch-wide verdict from one failed child.

    A current usable measurement belongs to the ordinary evidence comparison,
    including a nearer unknown-price lead. Its siblings' failures remain in the
    ledger and do not grant another call or complete the comparison. Reuse the
    owned/identity/catalog/observation/expiry validator, not a success flag.
    """
    from api.services.rental_completion import completion_failure_kind
    from api.services.rental_evidence_preview import reference_summaries
    state = getattr(tools, 'task_state', None)
    if state is None:
        return None
    if next(reference_summaries(tools, include_over_goal=True, factual_only=True), None) is not None:
        return None
    for node in state.nodes:
        if node.tool not in {'commute.check', 'commute.compare'} or node.status not in {'succeeded', 'failed'}:
            continue
        source = tools.sources.get(node.source_id, {})
        observed = tools.observations.get(node.source_id, {})
        if (not node.tool_run_id or source.get('tool_run_id') != node.tool_run_id
                or source.get('tool') != node.tool or observed.get('tool') != node.tool):
            continue
        children = observed.get('route_observations', ()) if node.tool == 'commute.compare' else (observed,)
        if any(child.get('status') in {'failed', 'unavailable'} for child in children):
            reason = completion_failure_kind(tools, observations=(observed,))
            if reason in {'authentication_failed', 'local_limit', 'observed_unavailable'}:
                return reason
    return None


def source_verification_projection(tools):
    from api.services.rental_active_goals import active_goals
    from api.services.rental_advice_delivery import (
        _REPLY_LIMIT,
        AdvicePresentationLimit,
        _family_card_handle,
        _price,
    )
    from api.services.rental_progressive_gate import (
        current_plan,
        decision_for,
        personal_publication_allowed,
    )
    from api.services.rental_task_lifecycle import display_limit

    state = getattr(tools, 'task_state', None)
    result = getattr(tools, 'search_result', None)
    if (getattr(tools, 'task_protocol', None) != 'rental-task-context-v2'
            or state is None or state.owner_id != str(tools.user_id)
            or state.task_id != str(tools.task_id) or state.message_id != tools.message_id
            or state.epoch != tools.context_epoch_start_turn or state.search_paused
            or not any(g.kind == 'personal_comparison' for g in active_goals(tools))
            or state.update_obligation and state.update_obligation.unresolved
            or result is None or getattr(tools, 'search_is_partial', False)
            or tools.search_identity != state_identity(tools.state)
            or tools.state.pending_clarifications or not result.projection):
        return None
    from api.services.rental_completion import readiness
    if not readiness(tools).ready:
        return None
    plan = current_plan(tools)
    if plan is None:
        return None
    # Preference refinement concerns its evidenced candidate set. Generic
    # pending-source previews may show unrelated restricted advertisements and
    # cannot replace this question or sever its continuation proof.
    if plan.action == 'ask_user' and plan.question and plan.question.target_fields:
        return None
    failure = terminal_route_failure(tools) if plan.action == 'compare_eligible' else None
    mode = 'route_incomplete' if failure else 'source_verification'
    if plan.action == 'ask_user' and plan.question:
        mode = 'user_clarification'
    if plan.action not in {'verify_source', 'ask_user'} and not failure:
        return None
    entries = []
    chinese = chinese_response(tools)
    from api.services.rental_ad_families import likely_advertisement_family
    fresh = getattr(tools, 'fresh_discovery_ids', None)
    for row in result.listings:
        if fresh is not None and row.listing_id not in fresh:
            continue
        if (not personal_publication_allowed(row, tools.state)
                or row.listing_id not in tools.observed_listing_ids or not row.is_active
                or not row.is_latest_observation):
            continue
        decision = decision_for(row, tools)
        if not pending_comparable(row, decision, mode=mode):
            continue
        handle = _family_card_handle(row, tools)
        price = _price(row, decision, tools.state, chinese=chinese)
        if not handle or not price or any(likely_advertisement_family(row, prior[0]) for prior in entries):
            continue
        entries.append((row, decision, handle, price, None))
        if len(entries) >= min(2, display_limit(tools)):
            break
    if not entries:
        return None
    reply = ('以下只暂定比较已读取广告的报价和房间事实，不是适合你的推荐。关键硬条件仍缺来源依据，通勤未核实，找房任务尚未完成；预算、人数和其他硬条件都没有放宽。\n'
        if chinese else 'This provisional comparison covers read advertisement prices and room facts, not suitable recommendations. Material hard conditions and commute remain unverified; the task is incomplete and no requirement is relaxed.\n')
    if mode == 'user_clarification':
        reply = ('先展示已读取的广告线索，供你决定是否继续了解；租客条件尚未确认，不代表适合你，通勤与当前空房仍待核实。\n'
            if chinese else 'These read advertisement leads let you decide what to inspect next. Tenant eligibility is unresolved; these are not suitable recommendations. Commute and current availability remain unverified.\n')
    if mode == 'route_incomplete':
        statuses = {
            'authentication_failed': ('路线服务认证失败，本轮已尝试但未取得通勤结果。', 'Route authentication failed after an actual attempt; no commute result was obtained. '),
            'local_limit': ('本轮路线调用或并发额度限制，已尝试但通勤仍未核实。', 'The actual route attempt reached a local call/concurrency limit; commute remains unverified. '),
            'observed_unavailable': ('本轮路线尝试没有取得可用结果，通勤仍未核实。', 'The actual route attempt returned no usable result; commute remains unverified. '),
        }
        reply = statuses[failure][0 if chinese else 1] + (
            '以下只暂定比较已读取广告的报价和房间事实，不是适合你的推荐；通勤硬要求没有放宽，不能认定整体匹配或找房任务完成。\n'
            if chinese else 'This provisional comparison covers only read advertisement prices and room facts, not suitable recommendations. Hard commute requirements are unchanged; overall fit and the housing task remain incomplete.\n')
    from api.domain.rental_claim_projection import project_rental_claims
    from api.services.rental_progressive_gate import scoped_evidence_gaps
    from api.services.rental_source_quotation import diagnostic_occurrences
    quotations = []
    for index, (row, decision, handle, price, _) in enumerate(entries, 1):
        reply += f'\n{index}. ' + (row.address or row.source_name) + ' ' + price[1] + '\n' + price[0] + '\n'
        projection = project_rental_claims(row, decision)
        diagnostics = projection.conflict_diagnostics(chinese=chinese)
        fragment = ('待核实：' if chinese else 'Still unverified: ') + (
            ''.join(diagnostics) if diagnostics else projection.next_verification) + '\n'
        quotations.extend(diagnostic_occurrences(fragment, row, handle,
            (*projection.source_terms, *projection.terms), len(reply)))
        reply += fragment
    from api.services.rental_advice_comparison import comparison_text
    quotes = []
    offset = len(reply)
    reply += comparison_text(entries, chinese=chinese, state=tools.state,
        quotation_occurrences=quotes)
    reply += '\n' + scoped_evidence_gaps(tools, chinese=chinese)
    if mode == 'user_clarification':
        reply += '\n' + plan.question.text
    # Preserve this finite renderer's budget rather than truncating source proof.
    if len(reply) > _REPLY_LIMIT:
        raise AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    answer = AgentStep(action='answer', intent='preview', reply=reply,
        listing_ids=tuple(e[0].listing_id for e in entries),
        citations=tuple(dict.fromkeys(e[2] for e in entries)))
    from api.services.rental_source_quotation import issue_source_quotations
    quotations.extend(replace(q, reply_start=q.reply_start+offset,
        reply_end=q.reply_end+offset) for q in quotes)
    issue_source_quotations(answer, tools, quotations)
    from api.services.rental_completion import compose_task_auxiliaries
    answer = compose_task_auxiliaries(answer, tools)
    if len(answer.reply) > _REPLY_LIMIT:
        raise AdvicePresentationLimit('ANSWER.SOURCE_PRESENTATION_LIMIT')
    return SourceVerificationProjection(str(tools.user_id), str(tools.task_id), str(state.run_id),
        tools.search_identity, result.projection.catalog_revision, answer, mode)


def is_source_verification_answer(answer, tools):
    from api.services.rental_advice_delivery import AdvicePresentationLimit
    try:
        projection = source_verification_projection(tools)
    except AdvicePresentationLimit:
        return False
    return projection is not None and answer.model_dump(exclude={'action', 'calls'}) == projection.answer.model_dump(exclude={'action', 'calls'})


def source_verification_question_occurrence(answer, tools):
    """Persist only the exact question delivered in a validated pending preview."""
    import hashlib

    from api.services.rental_decision_rationale import QuestionOccurrence
    from api.services.rental_progressive_gate import current_plan
    if not is_source_verification_answer(answer, tools):
        return None
    plan = current_plan(tools)
    if plan is None or plan.action != 'ask_user' or plan.question is None:
        return None
    text = plan.question.text
    start = answer.reply.find(text)
    if start < 0:
        return None
    return QuestionOccurrence(question=plan.question, reply_start=start,
        reply_end=start+len(text), final_reply_sha256=hashlib.sha256(answer.reply.encode()).hexdigest())
