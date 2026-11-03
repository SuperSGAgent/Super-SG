"""Owned rationale goals over current portfolio or explicitly historical evidence.

Historical facts never enter the current matching/route ledger, and no provider
result is rebound to new preferences. This is not discovery or price authority.
"""
from copy import copy
from dataclasses import dataclass
from types import SimpleNamespace
from uuid import UUID

from api.domain.preference_identity import state_identity
from api.domain.rental_followthrough import rationale_request_goal


def _response_goal(tools):
    if getattr(tools, 'task_protocol', False):
        return getattr(tools, 'response_goal', None)
    return rationale_request_goal(tools.message)


def current_retained_ids(tools):
    from api.services.rental_advice_delivery import _family_card_handle
    from api.services.rental_progressive_gate import personalized_allowed
    result = getattr(tools, 'search_result', None)
    if (_response_goal(tools) is None or getattr(tools, 'context_reset', False)
            or result is None or tools.search_identity != state_identity(tools.state)
            or getattr(tools, 'search_is_partial', False) or getattr(tools, 'search_paused', False)):
        return ()
    baseline = set(getattr(tools, 'baseline_listing_ids', ()))
    return tuple(row.listing_id for row in result.listings if row.listing_id in baseline
        and row.listing_id in tools.observed_listing_ids and _family_card_handle(row, tools)
        and row.is_active and row.is_latest_observation and personalized_allowed(row, tools))[:2]


def rationale_comparison_call(tools, normal_call=None):
    from api.commute.capabilities import route_capabilities
    from api.domain.conversation_agent import CompareCommutes
    from api.domain.rental_dialogue import rental_dialogue_policy
    from api.services.candidate_pool import route_ledger
    checked = route_ledger(tools)
    retained = tuple(key for key in current_retained_ids(tools) if str(key) not in checked)
    request = getattr(tools, 'search_request', None)
    locality = getattr(tools, 'search_locality', None)
    if (not retained or not tools.allow_commute or request is None
            or len(request.destination_anchors) != 1 or locality is None or not locality.reference_address
            or not rental_dialogue_policy(tools.state).automatic_comparison_ready
            or not route_capabilities(tools.state)['requested_scenario_supported']):
        return normal_call
    normal = normal_call.listing_ids if normal_call else ()
    return CompareCommutes(tool='commute.compare', listing_ids=tuple(dict.fromkeys((*retained, *normal)))[:3])


def current_rationale_answer(tools):
    from api.services.rental_advice_delivery import source_bound_advice
    ids = current_retained_ids(tools)
    return source_bound_advice(tools, listing_ids=ids) if ids else None


def rationale_needs_current_comparison(tools):
    """A detail subset cannot discharge already authorized active comparison.

    Execution readiness, permissions and remaining original budgets remain the
    caller's existing closure checks. Proven complete historical facts avoid a
    redundant current read, without widening the historical disclosure scope.
    """
    from api.domain.rental_followthrough import has_unbound_conditional_scope
    if (_response_goal(tools) is None or has_unbound_conditional_scope(tools.message)
            or not getattr(tools, 'baseline_listing_ids', ())
            or getattr(tools, 'context_reset', False)):
        return False
    if tools.search_result is not None and not getattr(tools, 'search_is_partial', False):
        return False
    entries = _retained_comparison_entries(tools)
    return not _material_comparison_available(entries)


@dataclass(frozen=True)
class RetainedResponseEvidence:
    view: object
    selected_ids: tuple
    reply_sha256: str
    turn_sequence: int
    owner_id: str | None = None
    epoch: int = 0


def _owned_retained_evidence(tools):
    from api.domain.rental_followthrough import (
        existing_source_comparison_requested,
        has_unbound_conditional_scope,
    )
    from api.services.rental_progressive_gate import is_source_task
    evidence = getattr(tools, 'retained_response_evidence', None)
    legacy_scope_block = (not getattr(tools, 'task_protocol', False)
        and (existing_source_comparison_requested(tools.message)
             or has_unbound_conditional_scope(tools.message)))
    if (evidence is None or _response_goal(tools) is None or is_source_task(tools)
            or legacy_scope_block
            or getattr(tools, 'context_reset', False)
            or evidence.view.task_id != tools.task_id
            or evidence.owner_id != getattr(tools, 'user_id', None)
            or evidence.epoch != getattr(tools, 'context_epoch_start_turn', 0)):
        return None
    if getattr(tools, 'task_protocol', False):
        requested = {key for goal in tools.task_state.purpose.goals
            if goal.kind == 'explanation' for key in goal.listing_ids}
        if requested and not requested <= set(map(str, evidence.selected_ids)):
            return None
    return evidence


def _retained_comparison_entries(tools, *, routes=None):
    """Only original selected/disclosed rows admitted by the unchanged loader."""
    from api.domain.conversation_language import chinese_response
    from api.services.rental_advice_delivery import _price, _source_handle
    evidence = _owned_retained_evidence(tools)
    if evidence is None:
        return ()
    view = evidence.view
    if routes is None:
        from api.services.rental_evidence_preview import reference_summaries
        routes = {route.row.listing_id: route for route in reference_summaries(
            view, factual_only=True, include_over_goal=True)} if _same_historical_route_context(tools, view) else {}
    entries = []
    for row in view.search_result.listings:
        if row.listing_id not in view.observed_listing_ids:
            continue
        handle, decision = _source_handle(row, view), view.decision(row)
        if handle and decision is not None:
            entries.append((row, decision, handle,
                _price(row, decision, view.state, chinese=chinese_response(tools)),
                (routes or {}).get(row.listing_id)))
    entries.sort(key=lambda entry: entry[0].listing_id not in evidence.selected_ids)
    return tuple(entries)


def _same_historical_route_context(tools, view):
    from api.domain.preferences import PreferenceField as F
    def identity(state):
        return state_identity(state.model_copy(update={'values': tuple(
            value for value in state.values if value.field != F.PRIORITY)}))
    return identity(tools.state) == identity(view.state)


def _material_comparison_available(entries):
    """A concrete second source fact/blocker, not canonical prose equality.

    Use the existing offer decision and room-facet ledger; mere missing data or
    a second internal ID is not a delivered material comparison.
    """
    from api.domain.rental_room_facets import published_room_comparison_facets
    if len(entries) < 2:
        return False
    for row, decision, _, priced, route in entries[1:]:
        if (priced or decision.price_issues or route and entries[0][4]
                or any(condition.quote and condition.outcome in {'conflict', 'needs_source'}
                    for condition in decision.conditions)
                or any(facet.status in {'present', 'absent', 'conflict'}
                    for facet in published_room_comparison_facets(row, decision=decision))):
            return True
    return False


def rationale_material_comparison_delivered(answer, tools):
    """Independent material subgoal on the exact final canonical answer."""
    from api.services.rental_advice_delivery import _price, source_advice_projection
    if is_retained_response(answer, tools):
        return _material_comparison_available(_retained_comparison_entries(tools))
    projection = source_advice_projection(tools, listing_ids=answer.listing_ids)
    if (projection is None or projection.answer.model_dump(exclude={'action', 'calls'})
            != answer.model_dump(exclude={'action', 'calls'})):
        return False
    ids = (*projection.answer.listing_ids, *projection.compared_alternative_ids)
    rows = {row.listing_id: row for row in tools.search_result.listings}
    entries = []
    from api.services.rental_evidence_preview import reference_summaries
    routes = {item.row.listing_id: item for item in reference_summaries(
        tools, include_over_goal=True, factual_only=True)}
    for key in ids:
        row = rows[key]
        decision = tools.decision(row)
        entries.append((row, decision, '', _price(row, decision, tools.state), routes.get(key)))
    return _material_comparison_available(entries)


def load_retained_response_evidence(session, *, user_id, task_id, epoch):
    """Only successful original observations from an actual validated delivery."""
    import hashlib

    from sqlalchemy import select

    from api.domain.preferences import PreferenceState
    from api.domain.rental_decision import RentalDecision
    from api.domain.search import ListingSearchResult
    from api.persistence.models import (
        RentalPreferenceTurn,
        RentalWorkflowEvent,
        RentalWorkflowRun,
        RentalWorkflowToolRun,
    )
    from api.services.conversation_context import displayed_historical_rows
    from api.services.rental_displayed_sources import EVENT, proven_displayed_rows
    from api.services.rental_preferences import RentalPreferenceService

    RentalPreferenceService(session)._owned_task(user_id, task_id)
    turns = session.scalars(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id == task_id, RentalPreferenceTurn.sequence >= epoch
    ).order_by(RentalPreferenceTurn.sequence.desc()).limit(12))
    for turn in turns:
        try:
            payload = turn.response_payload or {}
            agent = payload.get('conversation_agent') or {}
            run = session.get(RentalWorkflowRun, turn.workflow_run_id) if turn.workflow_run_id else None
            if (run is None or run.task_id != task_id or run.status != 'completed'
                    or run.client_message_id != turn.client_message_id
                    or agent.get('final_answer_valid') is not True
                    or agent.get('context_epoch_start_turn', 0) != epoch
                    or (run.response_payload.get('conversation_agent') or {}).get('final_answer_valid') is not True
                    or payload.get('reply') != turn.assistant_reply or run.response_payload.get('reply') != turn.assistant_reply):
                continue
            selected = displayed_historical_rows(payload)
            # Source-only reads are not a retained personal choice.
            if not selected or not (payload.get('advisor') or {}).get('candidate_ids'):
                continue
            personal_delivery = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == run.id,
                RentalWorkflowEvent.event_type == 'agent.source_bound_advice'))
            personal_proof = personal_delivery.payload if personal_delivery else None
            if (not isinstance(personal_proof, dict)
                    or personal_proof.get('source_facts_not_free_model_prose') is not True
                    or personal_proof.get('listing_ids') != payload['advisor']['candidate_ids']):
                continue
            raw_result = (payload.get('recommendation') or {}).get('search_result')
            if not raw_result:
                continue
            result = ListingSearchResult.model_validate(raw_result)
            state = PreferenceState.model_validate(turn.preference_state)
            reads = list(session.scalars(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == run.id, RentalWorkflowToolRun.task_id == task_id,
                RentalWorkflowToolRun.status == 'succeeded')))
            proof = session.scalar(select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == EVENT))
            disclosed = proven_displayed_rows(proof.payload, turn=turn, run=run, tool_runs=reads,
                owner_id=user_id, task_id=task_id, epoch=epoch) if proof else []
            allowed = {row['listing_id'] for row in (*selected, *disclosed)}
            rows = {row.listing_id: row for row in result.listings if str(row.listing_id) in allowed}
            decisions, sources, observations, mappings = {}, {}, {}, {}
            citations = agent.get('citations') or {}
            for tool in reads:
                handles = [handle for handle, metadata in citations.items() if metadata.get('tool_run_id') == str(tool.id)]
                data = tool.result or {}
                if tool.tool_name in {'listings.search', 'listings.detail'}:
                    cards = [card for field in ('listings', 'exploration_candidates') for card in data.get(field, ())]
                    if isinstance(data.get('listing'), dict): cards.append(data['listing'])
                    for card in cards:
                        key = card.get('listing_id')
                        if key not in allowed or not card.get('observation_id') or not card.get('rental_decision'):
                            continue
                        parsed = RentalDecision.model_validate(card['rental_decision'])
                        if parsed.listing_id != key or parsed.observation_id != card['observation_id']:
                            continue
                        uid = UUID(key)
                        if uid not in rows:
                            rows[uid] = SimpleNamespace(**{**card, 'listing_id': uid,
                                'observation_id': UUID(card['observation_id']),
                                'description': card.get('description') or card.get('source_excerpt') or '',
                                'is_active': True, 'is_latest_observation': True,
                                'hard_failure_reasons': (), 'advisor_evidence': None})
                        if str(rows[uid].observation_id) != card['observation_id']: continue
                        decisions[uid] = parsed
                    for handle in handles:
                        bound_handle = f'retained-{turn.sequence}-{handle}'
                        sources[bound_handle] = {**citations[handle], 'authority': 'previously_validated_response_only'}
                        observations[bound_handle] = {'tool': tool.tool_name, **data}
                        mappings[bound_handle] = {UUID(card['listing_id']) for card in cards if card.get('listing_id') in allowed}
                elif tool.tool_name == 'commute.compare':
                    for child in data.get('route_observations', ()):
                        handle = child.get('source_id')
                        key = child.get('listing', {}).get('listing_id')
                        if handle not in handles or key not in allowed: continue
                        bound_handle = f'retained-{turn.sequence}-{handle}'
                        sources[bound_handle] = {**citations[handle], 'authority': 'previously_validated_response_only'}
                        observations[bound_handle] = {'tool': 'commute.check', **child}
                        mappings[bound_handle] = {UUID(key)}
            selected_ids = tuple(UUID(row['listing_id']) for row in selected if UUID(row['listing_id']) in decisions)
            if not selected_ids:
                continue
            view = SimpleNamespace(task_id=task_id, state=state,
                original=state.model_copy(update={'revision': turn.base_preference_revision}),
                search_result=SimpleNamespace(listings=tuple(rows.values()), projection=result.projection),
                search_identity=state_identity(state), observed_listing_ids=set(decisions),
                observations=observations, sources=sources, source_listing_ids=mappings,
                decision=lambda row, ledger=decisions: ledger.get(row.listing_id),
                message='', notes={}, journey=None, search_paused=True, search_is_partial=True)
            return RetainedResponseEvidence(view, selected_ids,
                hashlib.sha256(turn.assistant_reply.encode()).hexdigest(), turn.sequence, user_id, epoch)
        except (AttributeError, KeyError, TypeError, ValueError):
            # Stored JSON is untrusted; malformed history grants no authority.
            continue
    return None


def retained_response_answer(tools):
    """Historical explanation only: no selection IDs and no new current claims."""
    from api.domain.conversation_agent import AgentStep
    from api.domain.conversation_language import chinese_response
    from api.domain.room_quality import published_room_quality
    from api.services.rental_evidence_preview import reference_summaries
    evidence = _owned_retained_evidence(tools)
    if evidence is None:
        return None
    view = copy(evidence.view)
    view.message = tools.message
    view.response_language = 'Chinese' if chinese_response(tools) else 'English'
    chinese = chinese_response(tools)
    # Sorting priority does not change the measured scenario. Every route is
    # still validated against its ORIGINAL identity/revision/expiry below; no
    # historical observation is rebound to the current preference identity.
    same = _same_historical_route_context(tools, view)
    # No old observation is rebound to a changed endpoint, renter or requirement.
    routes = {route.row.listing_id: route for route in reference_summaries(
        view, factual_only=True, include_over_goal=True)} if same else {}
    reply = ('找房仍暂停。' if getattr(tools, 'search_paused', False) else '') if chinese else (
        'Search remains paused. ' if getattr(tools, 'search_paused', False) else '')
    reply += ('以下解释此前已验证答复的依据，不是新的适合推荐、当前报价确认或通勤达标结论。\n' if chinese else
        'These are the reasons in the earlier validated reply, not new recommendations, current price confirmation or commute-limit compliance.\n')
    citations, refs, plans, quotations = [], [], [], []
    from api.commute.answer_contracts import RoutePlan
    from api.services.rental_source_quotation import (
        diagnostic_occurrences,
        issue_source_quotations,
    )
    entries = _retained_comparison_entries(tools, routes=routes)
    for row, decision, handle, priced, route in entries:
        selected = row.listing_id in evidence.selected_ids
        label = row.address or row.title or 'Source'
        reply += '\n' + label + ('：此前保留它，' if selected and chinese else '：此前未确认适合，' if chinese else
            ': it was retained because ' if selected else ': suitability was not established; ')
        if selected and priced:
            reply += priced[0] + ('，对应当时已确认的人数和预算。' if chinese else ', compatible with the party and budget accepted then. ')
        elif priced:
            reply += ('当时的' if chinese else 'The earlier ') + priced[0] + ('；这不是当前适用报价或适合确认。' if chinese else
                '; this is not a current applicable quote or suitability confirmation. ')
        from api.domain.rental_claim_projection import project_rental_claims
        material = project_rental_claims(row, decision)
        if selected:
            for term in material.ordinary_fact_terms:
                if (term.topic in {'cooking', 'landlord_resident'}
                        and term.topic not in material.conflicted_topics
                        and any(condition.outcome == 'pass'
                            and condition.field == term.field and condition.span == term.span
                            and condition.reference == term.reference and condition.quote == term.quote
                            for condition in decision.conditions)):
                    fragment = (f'当时广告写“{term.quote}”。' if chinese else
                        f'The advertisement stated “{term.quote}”. ')
                    quotations.extend(diagnostic_occurrences(fragment, row, handle, (term,), len(reply)))
                    reply += fragment
        if selected and any(feature.feature == 'window' and feature.value for feature in published_room_quality(row, decision=decision).features):
            reply += ('当时广告写有窗。' if chinese else 'The advertisement stated a window. ')
        if not selected and 'monthly_offer_not_linked_to_requested_party' in decision.price_issues:
            reply += ('当时未核实你的人数适用的月租；其他入住人数或未核实计价周期的数字不能套用，也不能认定符合预算。' if chinese else
                'An applicable monthly rent for your party was unverified; another party size or unverified billing period cannot be substituted or establish budget fit. ')
        elif not selected and decision.price_issues:
            reply += ('当时该来源的月租口径仍有报价、人数或计价周期问题，不能据此认定符合预算。' if chinese else
                'The earlier source had unresolved price, party or billing-period evidence; it did not establish budget fit. ')
        # Historical and current diagnostic delivery share the exact source
        # material state; an earlier evaluator conflict is not source proof.
        diagnostic = ''.join(material.diagnostic_texts(chinese=chinese, historical=True))
        quotations.extend(diagnostic_occurrences(diagnostic, row, handle,
            (*material.source_terms, *material.terms), len(reply)))
        reply += diagnostic
        citations.append(handle)
        if route:
            reply += ('此前核查到的参考行程（原出发时刻，非新测、非房门全程）：\n' if chinese else
                'Previously checked reference journey at its original departure time, not newly measured or doorstep travel:\n')
            refs.append(route.reference(len(reply))); reply += route.text + '\n' + ' '.join(route.annotations)
            citations.append(route.source); plans.append(RoutePlan(source=route.source, purpose='estimate'))
        else:
            reason = _unavailable_historical_route(row, view, changed=not same, chinese=chinese)
            reply += reason + ('不能作为当前参考；这不等于从未测量或房源太远。' if chinese else
                'It is not a current reference, not evidence that no route was measured or the home is too far. ')
        reply += '\n'
    from api.services.candidate_pool import comparison_delivery_status
    from api.services.rental_advice_comparison import comparison_text
    from api.services.rental_requested_source_facets import requested_source_facets
    comparison_offset, facet_quotations, facet_deliveries = len(reply), [], []
    reply += comparison_text(entries, chinese=chinese, state=view.state, purpose='retained',
        quotation_occurrences=facet_quotations, facet_deliveries=facet_deliveries,
        source_facet_requests=requested_source_facets(tools.message, task_state=getattr(tools, 'task_state', None)),
        delivery_status=comparison_delivery_status(tools),
        labels=[('此前保留项' if chinese else 'Previously retained option') if entry[0].listing_id in evidence.selected_ids
            else (f'此前已展示线索{i+1}' if chinese else f'Previously disclosed source {i+1}')
            for i, entry in enumerate(entries)])
    from dataclasses import replace
    quotations.extend(replace(item, reply_start=item.reply_start + comparison_offset,
        reply_end=item.reply_end + comparison_offset) for item in facet_quotations)
    if not _material_comparison_available(entries):
        reply += ('\n房间条件与近校的具体取舍比较尚未完成：此前实际展示并验证的来源范围内，还没有另一项有具体条件或阻碍依据的对照，不能补入未展示的旧线索。' if chinese else
            '\nThe material room-condition and proximity comparison remains incomplete: the verified disclosed scope has no second source with concrete facts or blockers; undisclosed old sources cannot be substituted. ')
        reasons = {'tool_budget_reserved': ('本轮工具额度已用完。', 'The original turn tool allowance is exhausted. '),
            'time_budget_reserved_for_answer': ('剩余时间需留给答案交付。', 'Remaining time is reserved for delivery. '),
            'token_budget_reserved_for_answer': ('剩余内容额度需留给答案交付。', 'Remaining token allowance is reserved for delivery. ')}
        stop = getattr(tools, 'exploration_stop_reason', None)
        if stop in reasons:
            reply += reasons[stop][0 if chinese else 1]
    from api.services.rental_decision_rationale import objective_explanation
    reply += ('当前排序目标：' if chinese else 'Current comparison objective: ')
    reply += objective_explanation(tools.state, chinese=chinese)
    reply += ('仅凭接近预算或更贵，不能认定房间更好、最近或最好。' if chinese else
        'Spending closer to the budget or paying more does not establish better quality, closest location or a best option.')
    if not refs:
        reply += ('当前有效来源或行程依据仍不足，需在你授权的范围内重新核实，不能制造新的推荐理由。' if chinese else
            'Current source or journey evidence is insufficient; revalidation requires your authorized scope, not invented recommendation reasons.')
    question = _retained_material_question(tools, evidence, routes)
    if question is not None:
        reply += '\n' + question.text
    else:
        from api.services.rental_decision_rationale import (
            material_question_completion_note,
        )
        reply += material_question_completion_note(tools, question=None, chinese=chinese)
    answer = AgentStep(action='answer', intent='advise', reply=reply,
        citations=tuple(dict.fromkeys(citations)), travel_references=tuple(refs), route_plans=tuple(plans))
    issue_source_quotations(answer, evidence.view, quotations, owner_tools=tools)
    from api.services.rental_source_facet_delivery import (
        issue_source_facet_delivery,
        shift_facet_deliveries,
    )
    return issue_source_facet_delivery(answer, evidence.view, shift_facet_deliveries(facet_deliveries, comparison_offset),
        scope_ids=tuple(entry[0].listing_id for entry in entries), owner_tools=tools)


def is_retained_response(answer, tools):
    canonical = retained_response_answer(tools)
    return canonical is not None and canonical.model_dump(exclude={'action', 'calls'}) == answer.model_dump(exclude={'action', 'calls'})


def validate_retained_response(answer, tools):
    from api.commute.answer_validation import validate_travel_answer
    from api.services.rental_price_validation import validate_advertised_monthly_prices
    view = tools.retained_response_evidence.view
    # Ordinary exact source/number/endpoint/expiry validators run against the
    # ORIGINAL factual view. No identity, binding, provider result or expiry edit.
    from api.services.rental_source_facet_delivery import validate_source_facet_delivery
    from api.services.rental_source_quotation import source_quotation_spans
    validate_source_facet_delivery(answer, view, owner_tools=tools)
    validate_travel_answer(answer, view, identity=state_identity(view.state),
        source_quote_spans=source_quotation_spans(answer, view, owner_tools=tools))
    validate_advertised_monthly_prices(answer, view)


def _unavailable_historical_route(row, view, *, changed, chinese):
    """Name only an established reason; absence is not proof of expiry."""
    from datetime import UTC, datetime
    if changed:
        return ('当前需求条件已改变，原路线没有重新绑定到新条件。' if chinese else
            'Requirements changed; the original route has not been rebound to them. ')
    for handle, observation in view.observations.items():
        if (row.listing_id not in view.source_listing_ids.get(handle, ())
                or observation.get('tool') != 'commute.check'):
            continue
        try:
            expiry = datetime.fromisoformat(observation.get('route', {}).get('expires_at', ''))
            if expiry.tzinfo is not None and expiry <= datetime.now(UTC):
                return ('此前路线证据已过期。' if chinese else 'The earlier route evidence has expired. ')
        except (TypeError, ValueError):
            pass
    return ('原始路线观测的有效证明不完整。' if chinese else
        'The original route observation lacks complete valid proof. ')


def _retained_material_question(tools, evidence, routes):
    from api.domain.conversation_language import chinese_response
    from api.services.rental_decision_rationale import rationale_material_question
    return rationale_material_question(tools,
        candidate_ids=tuple(str(key) for key in evidence.selected_ids),
        source_references=tuple(route.source for route in routes.values()),
        chinese=chinese_response(tools))


def rationale_question_occurrence(answer, tools):
    """Exact final canonical occurrence across current and historical delivery."""
    import hashlib

    from api.services.rental_advice_delivery import source_advice_question_occurrence
    from api.services.rental_decision_rationale import QuestionOccurrence
    from api.services.rental_source_verification import (
        source_verification_question_occurrence,
    )
    current = source_verification_question_occurrence(answer, tools)
    if current is not None:
        return current
    current = source_advice_question_occurrence(answer, tools)
    if current is not None:
        return current
    if not is_retained_response(answer, tools):
        return None
    # The canonical renderer already checked owner/task/epoch/reset and current
    # known/declined/history state. Rebuild its typed question, not draft prose.
    evidence = tools.retained_response_evidence
    question = _retained_material_question(tools, evidence, {})
    if question is None or not answer.reply.endswith('\n' + question.text):
        return None
    # Source references are explanatory context, not source-read/route authority.
    question = question.model_copy(update={'source_references': tuple(
        ref.source for ref in answer.travel_references)})
    return QuestionOccurrence(question=question, reply_start=len(answer.reply)-len(question.text),
        reply_end=len(answer.reply), final_reply_sha256=hashlib.sha256(answer.reply.encode()).hexdigest())
