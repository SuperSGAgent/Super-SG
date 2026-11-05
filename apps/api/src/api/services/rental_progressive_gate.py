"""One rental purpose/eligibility boundary for planners, answers and recovery.

An LLM presentation label is not authority to waive missing eligibility. Source
inspection is an independently authorized factual task, not personal matching.
"""
from api.domain.conversation_language import chinese_response
from api.domain.preference_identity import state_identity
from api.domain.rental_progressive import progressive_plan
from api.domain.rental_readiness import explicit_ad_browsing
from api.services.rental_active_goals import active_goals


def source_browse_ids(tools):
    """Only the current owned search view can supply new unqualified examples."""
    state = getattr(tools, 'task_state', None)
    purpose = getattr(state, 'purpose', None)
    result = getattr(tools, 'search_result', None)
    goals = tuple(g for g in active_goals(tools) if g.kind == 'source_browse') if purpose else ()
    if (not goals or state.search_paused or result is None
            or getattr(tools, 'search_is_partial', False)
            or tools.search_identity != state_identity(tools.state)
            or not getattr(getattr(result, 'projection', None), 'catalog_revision', None)):
        return set()
    limit = max(g.display_count for g in goals)
    return {row.listing_id for row in result.listings[:limit]
        if row.listing_id in tools.observed_listing_ids}


def source_inspection_ids(tools):
    if getattr(tools, 'task_protocol', False):
        purpose = tools.task_state.purpose if tools.task_state else None
        return source_browse_ids(tools) | {key for key in tools.observed_listing_ids if purpose and any(
            goal.kind in {'source_inspection', 'owned_comparison'} and str(key) in goal.listing_ids
            for goal in active_goals(tools))}
    if explicit_ad_browsing(tools.message):
        return set(tools.observed_listing_ids)
    from api.domain.rental_followthrough import source_consultation_requested
    from api.services.rental_source_consultation import consultation_ids
    if source_consultation_requested(tools.message):
        return set(consultation_ids(tools)) & set(tools.observed_listing_ids)
    return set()


def is_source_task(tools):
    if getattr(tools, 'task_protocol', False):
        purpose = tools.task_state.purpose if tools.task_state else None
        return bool(purpose and any(goal.kind in {'source_inspection', 'owned_comparison', 'source_browse'}
            for goal in active_goals(tools)) and not any(goal.kind == 'personal_comparison' for goal in active_goals(tools)))
    from api.domain.rental_followthrough import source_consultation_requested
    from api.services.rental_owned_comparison import comparison_ids
    from api.services.rental_source_consultation import consultation_ids
    return explicit_ad_browsing(tools.message) or bool(
        source_consultation_requested(tools.message) and consultation_ids(tools)) or bool(comparison_ids(tools))


def personal_publication_allowed(row, state):
    """Explicit feedback gate, independent of canonical candidate quality.

    Exact owned source inspection keeps its separate authority; this gate is
    only for automatic personal planning/publication, never an implicit restore.
    """
    return row.listing_id not in state.consultation.listing_feedback.rejected_listing_ids


def current_plan(tools):
    if (tools.search_result is None or tools.search_identity != state_identity(tools.state)
            or getattr(tools, "search_is_partial", False) or is_source_task(tools)):
        return None
    # Current whole-pool facts, not the first model page or the last draft IDs.
    from api.domain.advisor_ranking import prioritize_proximity, proximity_tier
    rows = tuple(row for row in tools.search_result.listings
        if personal_publication_allowed(row, tools.state))
    fresh = getattr(tools, "fresh_discovery_ids", None)
    if fresh is not None:
        selected = set(fresh)
        rows = tuple(row for row in rows if row.listing_id in selected)
    prefer_near = prioritize_proximity(tools.state)
    preferred = tuple(str(row.listing_id) for row in rows
        if proximity_tier(row) < 2) if prefer_near else ()
    decisions = tuple(decision_for(row, tools) for row in rows)
    plan = progressive_plan(decisions,
        tools.state, message=tools.message,
        preferred_ids=preferred,
        eligibility_answers=getattr(tools, "eligibility_answers", ()),
        previously_asked=() if getattr(tools, "context_reset", False) else getattr(tools, "progressive_question_history", ()))
    if plan.action == 'ask_user' and plan.question and not plan.question.target_fields:
        from api.services.rental_refinement import proximity_question
        question = proximity_question(tools, rows, decisions)
        if question is not None:
            return plan.model_copy(update={'question': question,
                'instruction': 'Clarify the user travel travel preference before tenant restrictions. Locality hints are not measured routes; retain the original goal and unknown source conditions.'})
    if plan.action == 'compare_eligible':
        from api.services.rental_refinement import refinement_question
        question = refinement_question(tools, rows, decisions)
        if question is not None:
            return plan.model_copy(update={'action': 'ask_user', 'question': question,
                'instruction': 'Known compatibility is not sufficient preference resolution. Ask this evidenced optional question, retain the owned goal, and continue after its validated answer. Unknown property facts remain unverified.'})
    # More options is not consent to replace a near-school baseline with
    # distant/unknown-location rooms just because their quotes are complete.
    # This uses source-linked locality priority, not a fabricated minute cutoff.
    if fresh is not None and prefer_near and plan.action == "compare_eligible":
        baselines = set(getattr(tools, "baseline_listing_ids", ()))
        retained_near = tuple(row for row in tools.search_result.listings
            if row.listing_id in baselines and proximity_tier(row) < 2
            and personalized_allowed(row, tools))
        fresh_near = any(str(row.listing_id) in plan.eligible_ids and proximity_tier(row) < 2
                         for row in rows)
        if retained_near and not fresh_near:
            import hashlib
            import json

            from api.domain.rental_progressive import MaterialQuestion
            signature = hashlib.sha256(json.dumps({"topic": "proximity_tradeoff",
                "priority": [(v.field.value, str(v.value), v.strength.value) for v in tools.state.values
                    if v.field.value in {"priority", "destination.school", "destination.workplace", "destination.frequent", "commute.max_minutes"}],
            }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if signature not in getattr(tools, "progressive_question_history", ()):
                text = ("前面较近的候选先保留。这批新增线索还没有确认同样便利的位置，不能因为报价完整就替换成更远的房源。你想继续以近校为先，还是也考虑通勤更久、房间条件更好的备选？"
                    if chinese_response(tools) else
                    "I will retain the earlier nearby candidate. The new leads do not yet establish an equally convenient location. Should I keep proximity first, or also compare longer-commute options with better room features?")
                question = MaterialQuestion(topic="proximity_tradeoff", text=text, signature=signature,
                    candidate_ids=tuple(str(row.listing_id) for row in rows),
                    source_references=tuple(f"observation:{row.observation_id}:source_locality" for row in retained_near))
                return plan.model_copy(update={"action": "ask_user", "question": question})
            return plan.model_copy(update={"action": "verify_source"})
    return plan



def personalized_allowed(row, tools):
    return personal_publication_allowed(row, tools.state) and decision_for(row, tools).eligibility == "eligible"


def presentation_ids(tools):
    if is_source_task(tools):
        return source_inspection_ids(tools)
    result = getattr(tools, "search_result", None)
    if result is None:
        return set()
    return {row.listing_id for row in result.listings
            if row.listing_id in tools.observed_listing_ids and personalized_allowed(row, tools)}


def decision_for(row, tools):
    decision = tools.decision(row) if hasattr(tools, "decision") else None
    if decision is not None and hasattr(decision, "eligibility"):
        return apply_current_route_limit(decision, row, tools)
    from api.domain.rental_decision import decision_evidence
    return apply_current_route_limit(decision_evidence(row, tools.state,
        reports=getattr(tools, "user_reports", ()),
        eligibility_answers=getattr(tools, "eligibility_answers", ())), row, tools)


def apply_current_route_limit(decision, row, tools):
    """A measured over-limit scenario cannot become a matching preview.

    This does not prove global optimality or certify the missing access legs.
    No synthetic geo/property fact is written from a station reference.
    """
    from datetime import UTC, datetime

    from api.domain.rental_decision import RentalCondition
    hard_limit = any(p.field.value == "commute.max_minutes" and p.strength == "hard"
                     for p in tools.state.values)
    if not hard_limit or decision.eligibility == "excluded":
        return decision
    catalog = getattr(getattr(getattr(tools, "search_result", None), "projection", None), "catalog_revision", None)
    for handle, observation in getattr(tools, "observations", {}).items():
        binding = observation.get("binding", {})
        if (observation.get("tool") != "commute.check"
                or observation.get("status") != "succeeded"
                or observation.get("preference_identity") != state_identity(tools.state)
                or observation.get("reference_goal_comparison") != "over_reference_goal"
                or not observation.get("measured_reference_route")
                or binding.get("listing_id") != str(row.listing_id)
                or binding.get("observation_id") != str(row.observation_id)
                or binding.get("task_id") != str(getattr(tools, "task_id", ""))
                or binding.get("catalog_revision") != catalog):
            continue
        try:
            expiry = datetime.fromisoformat(observation["route"]["expires_at"])
            if expiry.tzinfo is None or expiry <= datetime.now(UTC):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        condition = RentalCondition(topic="commute", outcome="conflict",
            field="commute.max_minutes", quote="Current measured reference scenario exceeds accepted hard limit",
            reference=handle)
        return decision.model_copy(update={"eligibility": "excluded",
            "automatic_route": "excluded_known_conflict", "conditions": (*decision.conditions, condition)})
    return decision


def measurement_allowed(row, tools):
    decision = decision_for(row, tools)
    # A missing price may still be explored, but not an unresolved tenant rule.
    return decision.eligibility != "excluded" and all(
        c.outcome == "pass" or c.outcome == "needs_source" and c.topic == "party_monthly_price"
        for c in decision.conditions)


def _validate_named_sources(answer, tools):
    """A selected safe ID cannot launder a different unbound housing claim.

    This is a source-identity fence, not sentiment classification: a nonselected
    advertisement name must either be an explicitly inspected source or be
    locally and unambiguously withheld. Arbitrary market-wide language is not
    claimed to be fully understood by this bounded check.
    """
    import re

    from api.services.rental_advice_delivery import is_canonical_source_advice
    from api.services.rental_completion_delivery import is_canonical_completion_evidence

    # A server-composed answer is already bound to its selected observation,
    # offer and route. A different advertisement can share its address/name;
    # that duplicate must not turn a safe selected source into an unbound one.
    # Equality covers the entire payload, so arbitrary prose cannot borrow it.
    from api.services.rental_owned_comparison import is_canonical_owned_comparison
    from api.services.rental_source_browse import is_canonical_source_browse
    if (is_canonical_source_advice(answer, tools) or is_canonical_owned_comparison(answer, tools)
            or is_canonical_completion_evidence(answer, tools)
            or is_canonical_source_browse(answer, tools)):
        return
    permitted = set(answer.listing_ids) | source_inspection_ids(tools)
    result = getattr(tools, "search_result", None)
    if result is None:
        return
    from api.services.rental_source_consultation import original_quotation_spans
    quoted = original_quotation_spans(answer, tools)
    withheld = re.compile(r"不(?:能|会)?推荐|不适合|不满足|不符合|已排除|先排除|暂不|未确认|待确认|待核实|不能认定|不能当作|不算匹配|\b(?:excluded|not suitable|not recommend|unconfirmed|not a match)\b", re.IGNORECASE)
    for row in result.listings:
        if row.listing_id in permitted or personalized_allowed(row, tools):
            continue
        for text in (getattr(row, "title", None), getattr(row, "address", None)):
            if not text or len(text.strip()) < 5:
                continue
            for match in re.finditer(re.escape(text.strip()), answer.reply, re.IGNORECASE):
                # The shared attestation proves the exact owned original
                # occurrence, not the advertiser's claim of suitability. A
                # same-name different record must not reclassify quoted words
                # as our own recommendation. Headers/appended text get no span.
                if any(start <= match.start() and match.end() <= end
                       for start, end, _ in quoted):
                    continue
                # Qualification belongs to this local source mention, never a
                # blanket disclaimer about a different room elsewhere.
                left = max(answer.reply.rfind(p, 0, match.start()) for p in "。；;\n") + 1
                endings = [at for p in "。；;\n" if (at := answer.reply.find(p, match.end())) >= 0]
                clause = answer.reply[left:min(endings) if endings else len(answer.reply)]
                if not withheld.search(clause):
                    raise ValueError("RENTAL.PERSONAL_ELIGIBILITY_UNBOUND_SOURCE_CLAIM")


def validate_personalized_selection(answer, tools):
    from api.services.rental_source_verification import is_source_verification_answer
    if is_source_verification_answer(answer, tools):
        return
    _validate_named_sources(answer, tools)
    if not answer.listing_ids:
        return
    allowed_sources = source_inspection_ids(tools)
    rows = {row.listing_id: row for row in tools.search_result.listings} if tools.search_result else {}
    for listing_id in answer.listing_ids:
        if listing_id in allowed_sources:
            continue
        row = rows.get(listing_id)
        if row is None or not personalized_allowed(row, tools):
            raise ValueError("RENTAL.PERSONAL_ELIGIBILITY_UNRESOLVED")



def scoped_evidence_gaps(tools, *, decision_reader=None, chinese=True):
    """Explain only current scoped typed blockers, without new numeric claims.

    An over-limit measured reference is a conflict, not an unknown route. Missing
    source evidence remains unknown, never a reason to relax a user requirement.
    No listing identities, raw clauses or presumed sensitive facts are exposed.
    """
    rows = tools.search_result.listings
    fresh = getattr(tools, "fresh_discovery_ids", None)
    if fresh is not None:
        rows = tuple(row for row in rows if row.listing_id in set(fresh))
    read = decision_reader or (lambda row: decision_for(row, tools))
    decisions = tuple(read(row) for row in rows)
    conditions = tuple(c for decision in decisions for c in decision.conditions)
    pending = tuple(c for decision in decisions if getattr(decision, "eligibility", None) != "excluded"
                    for c in decision.conditions)
    labels = ({"party_monthly_price": "适用人数的月租口径", "cooking": "做饭规定",
        "landlord_resident": "屋主是否同住", "private_bathroom": "独立卫生间",
        "tenant_qualification": "入住资格条款", "unclassified_condition": "其他入住规则",
        "required_source_evidence": "硬条件对应的广告依据", "occupant_gender": "入住者性别条款",
        "occupants": "入住人数", "pets": "宠物规定", "smoking": "吸烟规定"} if chinese else
        {"party_monthly_price": "party-specific monthly rent", "cooking": "cooking rules",
        "landlord_resident": "owner co-residence", "private_bathroom": "private bathroom",
        "tenant_qualification": "tenant qualification", "unclassified_condition": "other tenancy rules",
        "required_source_evidence": "source proof of hard requirements", "occupant_gender": "occupant gender rules",
        "occupants": "occupancy", "pets": "pet rules", "smoking": "smoking rules"})
    field_labels = ({'lease.term': '租期', 'max_occupants': '可入住人数',
        'monthly_rent_sgd': '月租计价口径', 'two_occupant_rent_sgd': '两人总月租口径',
        'rental.privacy': '是否独享卧室'} if chinese else
        {'lease.term': 'lease term', 'max_occupants': 'permitted occupancy',
         'monthly_rent_sgd': 'monthly price basis', 'two_occupant_rent_sgd': 'two-person total monthly price',
         'rental.privacy': 'exclusive bedroom scope'})
    gaps = tuple(dict.fromkeys(field_labels.get(c.field, labels.get(c.topic, "其他广告条件" if chinese else "other source conditions"))
        for c in pending if c.outcome == "needs_source"))
    parts = []
    if any(c.topic == "commute" and c.outcome == "conflict" for c in conditions):
        parts.append("已测得的参考路线超过你设定的通勤硬上限的候选，已排除。" if chinese else
            "Candidates whose measured reference route exceeds your hard commute limit were excluded. ")
    if gaps:
        parts.append(("其余线索仍待核实：" + "、".join(gaps) + "。") if chinese else
            "Still unverified in the remaining leads: " + ", ".join(gaps) + ". ")
    return "".join(parts)


def progressive_answer(tools, *, search_paused=False):
    """A completed clarification step, never a claim of completed matching."""
    if search_paused:
        return None
    from api.services.rental_response_delivery import current_retained_ids
    if current_retained_ids(tools):
        # New-source uncertainty cannot discharge an independent request for
        # reasons supported by the still-compatible current retained portfolio.
        return None
    plan = current_plan(tools)
    if plan is None or plan.action == "compare_eligible":
        return None
    from api.domain.conversation_agent import AgentStep
    if plan.question:
        tools.delivered_progressive_question = plan.question
        return AgentStep(action="answer", intent="ask", reply=plan.question.text)
    chinese = chinese_response(tools)
    if (tools.search_result.listings and not any(personal_publication_allowed(row, tools.state)
            for row in tools.search_result.listings)):
        return AgentStep(action="answer", intent="advise", reply=(
            "当前已读线索都已被你明确排除，我不会把它们重新推荐。你的条件保持不变；这不代表全市场没有房源。"
            if chinese else "You explicitly rejected all current read leads; I will not recommend them again. Your requirements are unchanged, and this is not market-wide absence."))
    if plan.action == "verify_source":
        reply = ("目前找到的线索还有关键广告信息未确认，暂时不能当作符合要求的推荐。你的预算和硬条件没有放宽；我会把已确认适用的选择与待核实线索分开，不用未知信息替你作决定。"
            if chinese else "The current leads still lack material source evidence, so I cannot treat them as suitable matches. Your hard requirements are unchanged; confirmed-compatible options and unverified leads must remain separate.")
        details = scoped_evidence_gaps(tools, chinese=chinese)
        if details:
            reply = details + ("目前还不能确认这一批满足全部条件，预算、人数和通勤硬上限都保持不变。这不是全市场无房；后续仍可检查其他尚未核对的广告。" if chinese else
                "This batch is not established as meeting all requirements. Your budget, party size and hard commute bound are unchanged; this is not market-wide absence, and other unchecked ads can still be inspected.")
        if getattr(tools, "fresh_discovery_ids", None) is not None:
            retained = any(row.listing_id in set(getattr(tools, "baseline_listing_ids", ()))
                and personalized_allowed(row, tools) for row in tools.search_result.listings)
            if retained:
                reply = ("这批新增线索还缺关键广告依据，暂时不能确认是更合适的替代。之前比较过且仍符合已知条件的候选先保留；预算和硬条件不变，不会用信息未核实的新房源替换它们。"
                    if chinese else "The new leads still lack material source proof and are not established replacements. I will retain the earlier still-compatible candidates without relaxing your hard requirements.")
                reply += details
    elif plan.action == "question_already_addressed":
        reply = ("我不会反复追问你不想提供的信息，也不会把受这项限制的房源当作适合你的推荐。目前这批还没有确认适用的选择；继续时会优先检查没有这项限制的其他房源。"
            if chinese else "I will not repeat a question you chose not to answer or treat restricted ads as suitable. No compatible option is established in this batch; further comparison should prioritize alternatives without that restriction.")
    else:
        reply = ("目前检查的这批房源与已确认条件有冲突，我先不推给你，也不会自行放宽预算或入住要求。这不是全市场没有房源；下一步应继续检查其他候选。"
            if chinese else "The checked candidates conflict with your accepted requirements, so I will not recommend them or relax your limits. This is not evidence of market-wide absence; the next step is to inspect other candidates.")
    return AgentStep(action="answer", intent="advise", reply=reply)


def load_question_history(session, *, task_id, epoch):
    from sqlalchemy import select

    from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun
    payloads = session.scalars(select(RentalWorkflowEvent.payload).join(
        RentalWorkflowRun, RentalWorkflowRun.id == RentalWorkflowEvent.run_id).where(
        RentalWorkflowRun.task_id == task_id,
        RentalWorkflowEvent.event_type == "agent.rental_progressive_question").order_by(
        RentalWorkflowEvent.created_at.desc()).limit(50))
    return tuple(p["signature"] for p in payloads if isinstance(p, dict)
        and p.get("epoch", 0) == epoch and isinstance(p.get("signature"), str))


def load_dialogue_answers(session, *, task_id, epoch, message):
    """Current task's event-sourced closed answers; no guessed implied subject.

    Caller first authorizes/locks the owned task. Only an immediately preceding
    completed question may bind a bare choice. Events are written in the same
    transaction as the accepted turn and idempotent response, never in the model.
    """
    from sqlalchemy import select

    from api.domain.rental_eligibility_answers import (
        EligibilityAnswer,
        bind_eligibility_answer,
        reduce_eligibility_answers,
    )
    from api.persistence.models import (
        RentalPreferenceTurn,
        RentalWorkflowEvent,
        RentalWorkflowRun,
    )
    previous = ()
    snapshots = session.scalars(select(RentalWorkflowEvent.payload).join(
        RentalWorkflowRun, RentalWorkflowRun.id == RentalWorkflowEvent.run_id).join(
        RentalPreferenceTurn, RentalPreferenceTurn.workflow_run_id == RentalWorkflowRun.id).where(
        RentalWorkflowRun.task_id == task_id, RentalPreferenceTurn.task_id == task_id,
        RentalWorkflowEvent.event_type == "agent.rental_eligibility_answers").order_by(
        RentalPreferenceTurn.sequence.desc(), RentalWorkflowEvent.created_at.desc()).limit(50))
    for payload in snapshots:
        if isinstance(payload, dict) and payload.get("epoch") == epoch:
            previous = tuple(EligibilityAnswer.model_validate(value) for value in payload.get("answers", ()))
            break
    latest = session.scalar(select(RentalWorkflowRun.id).where(
        RentalWorkflowRun.task_id == task_id, RentalWorkflowRun.status == "completed").order_by(
        RentalWorkflowRun.created_at.desc()).limit(1))
    question = session.scalar(select(RentalWorkflowEvent.payload).where(
        RentalWorkflowEvent.run_id == latest,
        RentalWorkflowEvent.event_type == "agent.rental_progressive_question").order_by(
        RentalWorkflowEvent.created_at.desc()).limit(1)) if latest else None
    bound = None
    if isinstance(question, dict) and question.get("epoch", 0) == epoch:
        bound = bind_eligibility_answer(message, topic=question.get("topic", ""),
            question_signature=question.get("signature", ""), question_owned=True)
    return reduce_eligibility_answers(previous, bound, message=message), bound


def validate_personalized_delivery(answer, tools):
    """An executed personal search returns typed evidence or a controlled step.

    This is a purpose boundary, not an alias/claim regex. In particular an
    empty listing-ID array or ``intent=ask`` does not authorize unsupported
    property claims. Factual conversations without actual current discovery,
    source inspection, pauses and explicitly validated route presentations keep
    their separate contracts. Call after ordinary route/source validation.
    """
    if (getattr(tools, "search_paused", False) or is_source_task(tools)
            or getattr(tools, "search_is_partial", False)):
        return
    result = getattr(tools, "search_result", None)
    if (result is None or getattr(tools, "search_identity", None) != state_identity(tools.state)):
        return
    catalog = getattr(getattr(result, "projection", None), "catalog_revision", None)
    if not catalog:
        return
    identity = state_identity(tools.state)
    actual_search = any(
        observation.get("tool") == "listings.search"
        and observation.get("status") == "succeeded"
        and observation.get("catalog_revision") == catalog
        and observation.get("preference_identity", identity) == identity
        and (observation.get("binding", {}).get("task_id") in
             {None, str(getattr(tools, "task_id", ""))})
        and handle in getattr(tools, "sources", {})
        for handle, observation in getattr(tools, "observations", {}).items()
    )
    if not actual_search:
        return
    if (answer.itinerary_references or any(plan.purpose != "estimate" for plan in answer.route_plans)):
        return  # Existing prior validation must ground this explicit itinerary.
    from api.services.rental_source_verification import is_source_verification_answer
    if is_source_verification_answer(answer, tools):
        return
    from api.services.rental_advice_delivery import is_canonical_source_advice
    if is_canonical_source_advice(answer, tools):
        return

    def exact(candidate):
        if candidate is not None and getattr(tools, '_task_factual_component', None) is not None:
            from api.services.rental_completion import compose_task_auxiliaries
            candidate = compose_task_auxiliaries(candidate, tools)
        return candidate is not None and answer.model_dump(exclude={"action", "calls"}) == candidate.model_dump(exclude={"action", "calls"})

    # Validation must not change which question was actually delivered.
    marker = object()
    old_question = getattr(tools, "delivered_progressive_question", marker)
    try:
        controlled = progressive_answer(tools)
    finally:
        if old_question is marker:
            if hasattr(tools, "delivered_progressive_question"):
                del tools.delivered_progressive_question
        else:
            tools.delivered_progressive_question = old_question
    if exact(controlled):
        return
    from api.services.rental_completion import blocked_answer, completion_failure_kind
    # Generic incomplete-work output carries no property or service-failure
    # assertion. More specific intake/destination status requires its real gate.
    if exact(blocked_answer(tools, "RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED")):
        return
    if ('ANSWER.SOURCE_PRESENTATION_LIMIT' in getattr(getattr(tools, 'task_state', None), 'execution_blockers', ())
            and exact(blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT'))):
        return
    # A mixed batch can contain an over-limit measurement AND local-budget
    # failures. Neither negates the latter or makes this a provider outage.
    if completion_failure_kind(tools) and exact(blocked_answer(tools, "RENTAL.SELECTED_COMMUTE_UNAVAILABLE")):
        return
    from api.services.rental_completion import controlled_scoped_gap
    scoped_gap = controlled_scoped_gap(tools)
    if scoped_gap is not None and exact(scoped_gap[0]):
        return
    from api.domain.rental_readiness import rental_readiness
    if not rental_readiness(tools.state, tools.message).ready and exact(blocked_answer(tools, "RENTAL.INTAKE_REQUIRED")):
        return
    from api.services.rental_completion import DESTINATIONS
    locality = getattr(tools, "search_locality", None)
    if (any(value.field in DESTINATIONS for value in tools.state.values)
            and (locality is None or not locality.reference_address)
            and exact(blocked_answer(tools, "RENTAL.DESTINATION_UNRESOLVED"))):
        return
    raise ValueError("RENTAL.PERSONAL_DELIVERY_NOT_SOURCE_BOUND")
