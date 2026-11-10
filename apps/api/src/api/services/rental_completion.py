"""Business completion checks shared by previews, final answers and recovery."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from api.domain.conversation_language import chinese_response
from api.domain.preferences import PreferenceField as F
from api.domain.rental_readiness import intake_reply, rental_input_assessment
from api.services.rental_active_goals import active_goal_entries, active_goals

DESTINATIONS = {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}


def destination_clarification(state, observations):
    """Project only accepted needs and actual lookup results, never model text.

    Provider failures are not missing user input. Broad campus names may already
    have a verified reversible reference; those are not clarification questions.
    """
    from api.domain.rental_readiness import RentalDestinationClarification
    destinations = tuple((value.field, str(value.value)) for value in state.values
        if value.field in DESTINATIONS)
    queries = tuple(dict.fromkeys(query for _, query in destinations))
    if len(queries) > 1:
        return RentalDestinationClarification(reason='multiple',
            target_fields=tuple(field for field, _ in destinations), destinations=destinations)
    if len(queries) != 1:
        return None
    results = [value for value in observations.values() if value.get('tool') == 'places.lookup'
        and value.get('query') == queries[0]]
    if any(value.get('resolution_status') == 'resolved_reference' for value in results):
        return None
    unresolved = [value for value in results if value.get('status') == 'succeeded'
        and value.get('resolution_status') == 'unresolved' and isinstance(value.get('resolution'), dict)]
    if not unresolved:
        return None
    resolution = unresolved[-1]['resolution']
    addresses = tuple(dict.fromkeys(candidate['address'] for candidate in resolution.get('candidates', ())
        if isinstance(candidate, dict) and isinstance(candidate.get('address'), str)))[:5]
    return RentalDestinationClarification(reason='ambiguous' if resolution.get('ambiguous') else 'not_found',
        target_fields=tuple(field for field, _ in destinations), destinations=destinations,
        candidate_addresses=addresses)


def destination_clarification_reply(requirement, *, chinese):
    names = ' / '.join(dict.fromkeys(query for _, query in requirement.destinations))
    if requirement.reason == 'multiple':
        return (f'你已提供多个通勤目的地：{names}。目前本轮找房只能使用一个目的地，尚未搜索房源。'
            '请明确本轮保留哪个地点、取消哪个地点；我不会替你静默选择。' if chinese else
            f'You supplied multiple commute destinations: {names}. This comparison currently supports one destination and no homes have been searched. '
            'Please explicitly say which destination to keep and which to remove; I will not choose silently.')
    if requirement.reason == 'ambiguous':
        candidates = ('\n' + '\n'.join(f'{index}. {address}' for index, address in
            enumerate(requirement.candidate_addresses, 1))) if requirement.candidate_addresses else ''
        return (f'你已提供目的地 {names}，但地点查询返回多个地址，尚未搜索房源。'
            f'这些只是地点候选，不是房源：{candidates}\n请补充该地点的具体建筑地址或附近车站；若是学校，请说明校区或院系，以便区分；不需要具体房间号。'
            if chinese else f'You supplied {names}, but the place lookup returned multiple addresses. No homes have been searched. '
            f'These are place candidates, not housing listings:{candidates}\nWhich building address or nearby station should I use? For a school, specify its campus or faculty. An exact room is not needed.')
    return (f'你已提供目的地 {names}，但这次地点查询未找到可用参考点，尚未搜索房源；这不代表没有房源。'
        '请补充这个地点的英文全名、地址或附近车站，我会继续原来的找房任务。' if chinese else
        f'You supplied {names}, but this lookup found no usable reference point. No homes have been searched; this does not mean no homes exist. '
        'Please provide its full English name, address or nearby station so I can continue the original housing task.')


def current_destination_clarification(tools):
    state = getattr(tools, 'task_state', None)
    if state is None or state.version != 'rental-task-checkpoint-v2' or not set(state.execution_blockers) & {
            'TASK.DESTINATION_UNRESOLVED', 'TASK.DESTINATION_SCOPE_UNRESOLVED'}:
        return None
    return destination_clarification(tools.state, tools.observations)


def readiness(tools):
    personal = False
    if getattr(tools, 'task_protocol', None) == 'rental-task-context-v2':
        personal = any(goal.kind == 'personal_comparison' for goal in active_goals(tools))
        if not personal:
            from api.services.rental_active_goals import pending_intake_question_ids
            pending = pending_intake_question_ids(tools)
            origins = getattr(tools, '_continued_goal_origins', {})
            personal = any(key in pending and goal.kind == 'personal_comparison' for key, goal in origins.items())
    return rental_input_assessment(tools.state,
        "" if getattr(tools, "task_protocol", False) else tools.message, personal_comparison=personal)


def destination_lookup_applies(state, query):
    from api.domain.campus_references import campus_query
    from api.services.dynamic_places import compatible_expansion
    registered = campus_query(query)
    return any(v.field in DESTINATIONS and (v.value == query or
        (registered is not None and campus_query(str(v.value)) == registered)
        or compatible_expansion(str(v.value), query)) for v in state.values)


def intake_answer(tools):
    from api.domain.conversation_agent import AgentStep
    policy = readiness(tools)
    text = intake_reply(policy, chinese=chinese_response(tools))
    if policy.missing_fields:
        tools._canonical_intake_question = (policy.next_requirement, text)
        tools._canonical_intake_delivery = (policy.next_requirement, text, 0)
    return AgentStep(action="answer", intent="ask", reply=text)


class IntakeCompletionPolicy(BaseModel):
    """A saved intake step is not authority for a market/room-scope conclusion.

    Consume accepted business state and existing execution purpose, never infer
    needs or purpose from answer wording (or classify the user's bare number).
    """
    model_config = ConfigDict(frozen=True, extra="forbid")
    action: Literal["preserve", "ask_missing_core"]
    missing_fields: tuple[F, ...]


def intake_completion_policy(tools, *, response_requested=False, rejected_update=False,
                             unapplied_update=False):
    from api.domain.rental_followthrough import source_consultation_requested
    from api.services.requirement_receipts import has_saved_delta

    policy = readiness(tools)
    preserve = (policy.ready or not has_saved_delta(tools)
        or policy.explicit_browsing or source_consultation_requested(tools.message)
        or getattr(tools, "search_is_partial", False)
        or getattr(tools, "search_paused", False) or response_requested
        or rejected_update or unapplied_update or tools.state.pending_clarifications)
    return IntakeCompletionPolicy(action="preserve" if preserve else "ask_missing_core",
        missing_fields=policy.missing_fields)


def complete_intake_answer(tools, *, incomplete=False, **controls):
    """One bounded source-free projection after ordinary author/review/recovery.

    The receipt is independently rendered from the accepted delta, not copied
    from unvalidated model prose or restored dialogue facts. No housing scope,
    market judgement, inventory claim or disclosure requirement is introduced.
    """
    policy = intake_completion_policy(tools, **controls)
    if policy.action == "preserve":
        return None
    from api.services.requirement_receipts import requirement_receipt
    receipt = requirement_receipt(tools, incomplete=incomplete)
    question = intake_answer(tools)
    return question.model_copy(update={"reply": receipt.reply + " " + question.reply,
        "travel_references": receipt.travel_references})


def completion_gap(answer, tools):
    """Unknown results are not contradictions, but unchecked is not completed work."""
    if not answer.listing_ids or getattr(tools, "search_is_partial", False):
        return None  # Owned old-source consultation is not a new match.
    from api.services.rental_progressive_gate import is_source_task
    if getattr(tools, 'task_protocol', None) == 'rental-task-context-v2' and is_source_task(tools):
        return None  # Typed unqualified browsing/inspection is not a personal match.
    from api.services.rental_source_verification import is_source_verification_answer
    if is_source_verification_answer(answer, tools):
        return None  # Explicit incomplete source-verification preview, not fit.
    policy = readiness(tools)
    if policy.explicit_browsing:
        return None
    if not policy.ready:
        return "RENTAL.INTAKE_REQUIRED"
    from api.domain.rental_route_work import route_work_policy
    if not route_work_policy(tools).delivery_needs_route:
        return None  # Provisional source facts; not commute/goal completion.
    if not any(v.field in DESTINATIONS for v in tools.state.values):
        return None
    locality = getattr(tools, "search_locality", None)
    if locality is None or not locality.reference_address:
        return "RENTAL.DESTINATION_UNRESOLVED"
    from api.services.selection_commutes import selected_commute_coverage
    coverage = selected_commute_coverage(answer, tools)
    if any(v == "unchecked" for v in coverage.values()):
        return "RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED"
    if not any(v in {"measured_property_route", "measured_reference_route"} for v in coverage.values()):
        return "RENTAL.SELECTED_COMMUTE_UNAVAILABLE"
    return None


def completion_failure_kind(tools, *, observations=None):
    """Explain current observed work, not an inferred provider outage.

    Failed child calls have no route expiry; they are fenced by the current
    observed row and owned query. Measured hard conflicts are explained by the
    shared expiry-aware decision contract, never by an unbound duration here.
    """
    from datetime import UTC, datetime

    from api.domain.preference_identity import state_identity
    identity = state_identity(tools.state)
    if getattr(tools, "search_identity", identity) != identity:
        return None
    result = getattr(tools, "search_result", None)
    rows = {str(r.listing_id): r for r in result.listings} if result else {}
    catalog = getattr(getattr(result, "projection", None), "catalog_revision", None)
    reasons = set()
    current_observations = (getattr(tools, "observations", {}).values()
                            if observations is None else observations)
    for observation in current_observations:
        if observation.get("tool") not in {"commute.check", "commute.compare"}:
            continue
        if observation.get("binding", {}).get("task_id") not in {None, str(getattr(tools, "task_id", ""))}:
            continue
        if (observation.get("tool") == "commute.compare"
                and observation.get("code") == "ROUTE.DESTINATION_REFERENCE_UNRESOLVED"
                and not observation.get("route_observations")):
            locality = getattr(tools, "search_locality", None)
            if locality is None or not locality.reference_address:
                return "destination_unresolved"
        if observation.get("preference_identity") != identity:
            continue
        children = observation.get("route_observations", ()) if observation.get("tool") == "commute.compare" else (observation,)
        for child in children:
            listing = child.get("listing", {})
            row = rows.get(str(listing.get("listing_id")))
            if row is None or listing.get("observation_id") != str(row.observation_id):
                continue
            binding = child.get("binding", {})
            if binding.get("task_id") not in {None, str(getattr(tools, "task_id", ""))}:
                continue
            expiry = child.get("route", {}).get("expires_at")
            if expiry is not None:
                try:
                    parsed = datetime.fromisoformat(expiry)
                    if parsed.tzinfo is None or parsed <= datetime.now(UTC):
                        continue
                except (ValueError, TypeError):
                    continue
            # Batches already carry current owned query/catalog; direct calls
            # must carry their own task/catalog binding.
            batch_bound = (observation.get("tool") == "commute.compare"
                           and bool(catalog) and observation.get("catalog_revision") == catalog)
            direct_bound = (binding.get("task_id") == str(getattr(tools, "task_id", ""))
                            and bool(catalog) and binding.get("catalog_revision") == catalog)
            if not (batch_bound or direct_bound):
                continue
            reason = child.get("reason") or child.get("code")
            if reason:
                reasons.add(reason)
            elif child.get("status") in {"failed", "unavailable"} or child.get("route", {}).get("status") == "unavailable":
                reasons.add("ROUTE.OBSERVED_UNAVAILABLE")
    if "ROUTE.PROVIDER_AUTHENTICATION_FAILED" in reasons:
        return "authentication_failed"
    if reasons & {"ROUTE.CALL_BUDGET_EXHAUSTED", "ROUTE.CONCURRENCY_LIMIT"}:
        return "local_limit"
    if reasons:
        return "observed_unavailable"
    return None


def _renderable_measured_subset(tools):
    from api.services.rental_advice_delivery import source_bound_advice_subset
    measured_ids = tuple(dict.fromkeys(
        row.listing_id for row in tools.search_result.listings
        if any(observation.get("listing", {}).get("listing_id") == str(row.listing_id)
               and (observation.get("verified_route") or observation.get("measured_reference_route"))
               for observation in tools.observations.values()))) if tools.search_result else ()
    if measured_ids:
        useful, _ = source_bound_advice_subset(tools, listing_ids=measured_ids)
        if useful is not None and useful.listing_ids:
            return True
    return False


def controlled_scoped_gap(tools):
    """A current hard-constraint comparison gap, never a provider failure.

    A caller uses this only at a bounded terminal point, not to suppress
    available exploration. Untested compatible rows remain untested, not
    excluded and not proof of market-wide absence.
    """
    from api.domain.preference_identity import state_identity
    from api.services.rental_progressive_gate import (
        current_plan,
        decision_for,
        is_source_task,
    )
    result = getattr(tools, "search_result", None)
    if (result is None or tools.search_identity != state_identity(tools.state)
            or getattr(tools, "search_is_partial", False) or getattr(tools, "search_paused", False)
            or not readiness(tools).ready or is_source_task(tools)):
        return None
    plan = current_plan(tools)
    if plan is not None and plan.question:
        return None
    # decision_for owns task/catalog/observation/identity/expiry validation.
    conflicts = any(condition.topic == "commute" and condition.outcome == "conflict"
        and condition.reference in tools.observations
        for row in result.listings for condition in decision_for(row, tools).conditions)
    if not conflicts or _renderable_measured_subset(tools):
        return None
    return blocked_answer(tools, "RENTAL.SCOPED_COMPARISON_INCOMPLETE"), "scoped_hard_constraint_gap"


def controlled_route_failure(tools):
    """Close a known no-useful-result outcome without another model author.

    A failure never overrides a currently renderable, qualified measurement.
    The caller must still bind and validate the returned canonical answer.
    """
    if (getattr(tools, "search_is_partial", False)
            or getattr(tools, "search_paused", False)
            or not readiness(tools).ready or readiness(tools).explicit_browsing):
        return None
    kind = completion_failure_kind(tools)
    if kind is None or _renderable_measured_subset(tools):
        return None
    return blocked_answer(tools, "RENTAL.SELECTED_COMMUTE_UNAVAILABLE"), kind


def blocked_answer(tools, reason):
    """No unmeasured house push, invented route or claim that no stock exists."""
    from api.domain.conversation_agent import AgentStep
    if reason == 'ANSWER.SOURCE_PRESENTATION_LIMIT':
        return AgentStep(action='answer', intent='advise', reply=(
            '已取得的广告证据较长，这次未能在回复长度限制内完整交付比较，因此不展示可能缺少依据的房源结论。已保存条件保留，比较仍未完成；这不是没有房源，也不是通勤查询失败。'
            if chinese_response(tools) else
            'The acquired advertisement evidence exceeds the reply presentation limit, so this round cannot deliver its complete comparison or show unsupported listing conclusions. Saved requirements are retained and the comparison is incomplete; this is not no inventory or a commute failure.'))
    if reason in {'RENTAL.SCOPED_COMPARISON_INCOMPLETE', 'RENTAL.SELECTED_COMMUTE_UNAVAILABLE'}:
        from api.services.rental_completion_delivery import completion_evidence_answer
        evidenced = completion_evidence_answer(tools)
        if evidenced is not None:
            return evidenced
    if reason == 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED':
        from api.services.rental_progressive_gate import (
            current_plan,
            progressive_answer,
        )
        plan = current_plan(tools)
        if plan is not None and plan.action != 'compare_eligible':
            from api.services.rental_advice_delivery import _source_handle
            # An unfinished internal pool (including an empty one) cannot
            # establish that a current batch was read or conflicted. Reuse the
            # same completed source receipt required by the fallback below.
            if any(_source_handle(row, tools) is not None
                   for row in getattr(tools.search_result, 'listings', ())):
                controlled = progressive_answer(tools, search_paused=getattr(tools, 'search_paused', False))
                if controlled is not None:
                    return controlled
    chinese = chinese_response(tools)
    task = getattr(tools, 'task_state', None)
    blockers = task.execution_blockers if task is not None and task.version == 'rental-task-checkpoint-v2' else ()
    if reason == 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED':
        if 'TASK.ROUTE_CAPABILITY_NOT_ADMITTED' in blockers:
            return AgentStep(action='answer', intent='advise', reply=(
                '当前运行配置没有开放租房通勤查询，所以本轮不能完成适合你的房源比较。'
                '你的条件已保留；需要维护人员检查并按授权启用路线能力后才能继续。你也可以另外要求仅查看广告原文，但它们不能当作已核实适合的推荐。'
                if chinese else 'The current runtime has not enabled rental commute queries, so this round cannot complete a suitable-home comparison. '
                'Your requirements are retained. An operator must check and enable the authorized route capability before comparison can continue. '
                'You may separately request source-ad browsing, but those ads are not verified suitable recommendations.'))
        if 'TASK.ROUTE_SCENARIO_UNSUPPORTED' in blockers:
            from api.commute.capabilities import route_capabilities
            code = route_capabilities(tools.state)['unsupported_reason']
            details = {
                'ROUTE.MODE_UNSUPPORTED': ('当前路线接口仅支持公共交通或步行，不支持你要求的出行方式。', 'The current route adapter supports public transport or walking, not the requested travel mode. '),
                'ROUTE.ARRIVAL_TIME_UNSUPPORTED': ('当前路线接口只支持按出发时间查询，不能核实你要求的到达时间。', 'The current route adapter supports departure-time queries, not the requested arrival-time calculation. '),
                'ROUTE.TIME_RANGE_UNSUPPORTED': ('当前路线接口不能按你给出的完整时间范围完成通勤核验。', 'The current route adapter cannot verify the requested full time range. '),
                'ROUTE.CONFLICTING_TIME_REPRESENTATIONS': ('本轮同时保存了单次和周期时间安排，尚未确定用哪一组时间作通勤比较。', 'Both one-off and recurring time representations are retained, and this round cannot establish which schedule to use. '),
            }
            status = details.get(code, ('当前路线接口不支持这次要求的时间或出行情景。', 'The current route adapter does not support the requested time or travel scenario. '))[0 if chinese else 1]
            return AgentStep(action='answer', intent='advise', reply=status + (
                '这不是没有房源，预算和通勤要求没有被放宽，也没有改成默认出发时间。你可以明确选择受支持的出行方式和单次出发时间后继续，或另外要求仅查看广告原文。'
                if chinese else 'This is not evidence of no homes. Your budget and commute requirements have not been relaxed or changed to a default departure time. '
                'You can explicitly choose a supported travel mode and one-off departure time, or separately request source-ad browsing.'))
    failure = completion_failure_kind(tools)
    if failure == "destination_unresolved":
        reason = "RENTAL.DESTINATION_UNRESOLVED"
    if reason == "RENTAL.INTAKE_REQUIRED":
        return intake_answer(tools)
    if reason == "RENTAL.DESTINATION_UNRESOLVED":
        clarification = current_destination_clarification(tools)
        if clarification is not None:
            reply = destination_clarification_reply(clarification, chinese=chinese)
        elif (getattr(tools, 'task_protocol', None) == 'rental-task-context-v2'
                and 'TASK.DESTINATION_UNRESOLVED' in tools.task_state.execution_blockers):
            reply = ('你提供的目的地已保留，但地点查询本轮未能完成，因此尚未搜索房源。'
                '这是地点解析的执行问题，不是缺少租房预算，也不代表没有房源；单纯提高预算不能解决它。'
                if chinese else 'Your supplied destination is retained, but the place lookup could not complete, so homes have not been searched. '
                'This is an endpoint-resolution execution problem, not a missing rental budget or evidence of no homes; raising the budget alone cannot resolve it.')
            return AgentStep(action='answer', intent='advise', reply=reply)
        else:
            reply = ("这次还没定位到你上课或上班的地点，所以暂时不能判断哪些房源通勤方便，也不会先拿其他地区的广告当作合适推荐。这不代表没有房源。你可以补充地点的英文名称或附近车站，不需要具体楼栋。"
                if chinese else "I could not resolve the destination, so I cannot yet compare convenient commutes or recommend suitable homes. This does not mean there are no listings. An English place name or nearby station is enough; an exact building is not required.")
    elif reason == "RENTAL.SCOPED_COMPARISON_INCOMPLETE":
        from api.services.rental_progressive_gate import scoped_evidence_gaps
        reply = scoped_evidence_gaps(tools, chinese=chinese) + (
            "本轮还没有确认满足全部条件的选择；其余未测或资料待核实的候选仍不能判定。预算、人数和通勤硬上限不变，这不是全市场无房；后续可继续检查未核对的线索。"
            if chinese else "No choice is established as meeting all requirements in this round. Other unmeasured or source-pending candidates remain undetermined. Budget, party size and hard commute limits are unchanged; this is not market-wide absence, and unchecked leads may still be examined.")
    elif reason == "RENTAL.SELECTED_COMMUTE_UNAVAILABLE":
        if failure == "authentication_failed":
            status = "路线服务的认证这次失效了，部分通勤未能核实。" if chinese else "Route authentication failed, leaving some commutes unverified. "
        elif failure == "local_limit":
            status = "本轮路线查询已达到调用或并发限制，部分候选的通勤还没有测得；这不表示路线服务没有可用行程。" if chinese else "This round reached its route-call or concurrency limit, leaving some candidates unmeasured; this is not proof that the route service has no usable journeys. "
        else:
            status = "部分候选这次未取得可用的通勤结果，尚不能完成比较。" if chinese else "Some candidates lack usable commute results, so the comparison remains incomplete. "
        from api.services.rental_progressive_gate import scoped_evidence_gaps
        gaps = scoped_evidence_gaps(tools, chinese=chinese) if getattr(tools, "search_result", None) else ""
        reply = (status + gaps +
            "你的找房条件已保留，但这次还没完成比较，不会把这些未测得通勤的广告当作合适推荐。这不代表没有房源。"
            if chinese else status + gaps + "Your requirements are retained, but the commute comparison is incomplete; unmeasured ads are not suitable recommendations or evidence that no listings exist.")
    else:
        from api.domain.preference_identity import state_identity
        result = getattr(tools, "search_result", None)
        current_rows = (getattr(result, "listings", ()) if result is not None
            and getattr(tools, "search_identity", None) == state_identity(tools.state) else ())
        # A search may populate its internal pool before its remaining work
        # times out. Only a completed, registered and current source receipt
        # proves that the round actually returned a candidate advertisement.
        # Reuse the same exact source/observation binding as factual delivery;
        # neither an attempted tool nor its provisional pool is that proof.
        from api.services.rental_advice_delivery import _source_handle
        if any(_source_handle(row, tools) is not None for row in current_rows):
            reply = ("本轮查到了候选广告，但尚未完成到目的地的通勤比较，暂时不能据此推荐哪套更合适。你的条件没有放宽；这些候选也不代表已经符合。"
                if chinese else "This round returned candidate advertisements, but their commutes have not been compared. They are not established matches, and your requirements have not been relaxed.")
        else:
            reply = ("本轮尚未取得可交付的房源比较，不能确认有符合条件的选择，也不能据此说没有房源。已成功保存的条件保留，尚未完成的查询与比较仍待处理。"
                if chinese else "This round has not produced a deliverable listing comparison. No suitable option is established, nor is market-wide absence. Successfully saved requirements remain; unfinished searches and comparisons are still pending.")
    return AgentStep(action="answer", intent="ask" if reason == "RENTAL.DESTINATION_UNRESOLVED" else "advise", reply=reply)


def continued_comparison_partial(tools):
    """An unexecuted/empty preview cannot close an owned comparison request.

    Preserve current observed facts through the existing scoped renderer; with
    no evidence at all, state only the actual execution limitation. No new call.
    """
    from api.domain.conversation_agent import AgentStep
    from api.services.rental_completion_delivery import completion_evidence_answer
    factual = completion_evidence_answer(tools)
    if factual is not None:
        return factual
    chinese = chinese_response(tools)
    reasons = {'tool_budget_reserved': ('本轮工具额度已用完。', 'The turn tool allowance is exhausted. '),
        'time_budget_reserved_for_answer': ('剩余执行时间需留给答案交付，未开始新的核查。', 'Remaining execution time is reserved for delivery; no new check was started. '),
        'token_budget_reserved_for_answer': ('剩余内容额度需留给答案交付。', 'Remaining token allowance is reserved for delivery. ')}
    reason = reasons.get(getattr(tools, 'exploration_stop_reason', None),
        ('当前还没有足够已核实的对比证据。', 'There is not enough verified comparison evidence yet. '))
    reply = ('继续比较尚未完成；已有条件保留。' if chinese else
        'Continued comparison is incomplete; your requirements are retained. ')
    reply += reason[0 if chinese else 1]
    reply += ('不能把预览或条件保存当作已比较完成，也不代表市场没有选择。' if chinese else
        'A preview or saved requirement is not a completed comparison or evidence of market-wide absence.')
    return AgentStep(action='answer', intent='advise', reply=reply)


def contact_preparation_answer(tools, *, displayed_ids=()):
    """Prepare questions, not external contact or advertisement-specific facts."""
    from api.domain.conversation_agent import AgentStep

    reply = ("可以先向房东核实这三点：\n"
        "1. 房间目前是否仍可出租，何时可入住？\n"
        "2. 最短租期、押金和提前退租条款是什么？\n"
        "3. 每月总费用包含哪些项目，水电、网络和冷气使用是否另收费或有限制？\n"
        "这些是待询问的问题，不代表房东已经确认；我没有代你发送消息。"
        if chinese_response(tools) else
        "Questions to ask the landlord:\n"
        "1. Is the room still available, and when can occupancy start?\n"
        "2. What are the minimum lease, deposit and early-termination terms?\n"
        "3. What is the total monthly cost, and are utilities, internet or air-conditioning extra or restricted?\n"
        "These are unconfirmed questions, not landlord statements. I have not sent a message on your behalf.")
    state = getattr(tools, "task_state", None)
    if (state is not None and state.version == "rental-task-checkpoint-v2"
            and not displayed_ids and not getattr(tools, "historical_listing_ids", ())):
        # Source reads are not display events. This truthful empty frontier
        # answers retention shortfalls without inventing a target count, a
        # qualified choice, permission to search, or landlord confirmation.
        reply = (("当前没有已展示房源可供保留；只能先准备联系问题，不能当作已经交出房源选择。\n\n"
            if chinese_response(tools) else
            "There are no disclosed homes to retain yet. These questions do not mean that housing choices have been delivered.\n\n") + reply)
    return AgentStep(action="answer", intent="advise", reply=reply)


def compose_task_auxiliaries(answer, tools):
    """Canonical independent response obligations share one final composition.

    This adds no source facts or permission. Source-only renderers use this
    exact builder when proving a combined result, rather than rejecting a safe
    contact/pause suffix simply because more than one goal was requested.
    """
    state = getattr(tools, 'task_state', None)
    if state is None or state.version != 'rental-task-checkpoint-v2':
        return answer
    kinds = {goal.kind for goal in active_goals(tools)} if state.purpose else set()
    pieces = []
    if 'contact_preparation' in kinds:
        pieces.append(contact_preparation_answer(tools, displayed_ids=answer.listing_ids).reply)
    if state.unresolved_goal_obligations:
        pieces.append('你要求核对的广告尚未对应到可读取的已展示来源，因此暂时不能对它们作具体比较；这不会授权新搜索，也不代表房源不存在。'
            if chinese_response(tools) else
            'The advertisements requested for inspection are not bound to readable disclosed sources, so their specific comparison remains incomplete. This does not authorize a new search or establish that the homes do not exist.')
    current_ids = {entry.goal_id for entry in active_goal_entries(tools)}
    inactive_work = [ref for ref in state.continued_work if ref.goal_id not in current_ids
        and ref.goal_id in getattr(tools, '_continued_goal_origins', {})]
    if inactive_work and kinds <= {'needs'}:
        pieces.append('先前已接受的找房或广告任务仍未完成；本轮没有因此恢复新的搜索或路线。'
            if chinese_response(tools) else
            'Previously accepted housing or advertisement work remains unfinished; this turn has not resumed new searches or routes.')
    if state.accepted_control is not None and state.accepted_control.action == 'pause' and state.search_paused:
        pieces.append('已暂停新的找房搜索和路线查询。' if chinese_response(tools) else
            'New housing searches and route queries are paused.')
    original = answer
    component = getattr(tools, '_task_factual_component', None)
    for piece in pieces:
        if piece not in answer.reply:
            answer = answer.model_copy(update={'reply': answer.reply + '\n\n' + piece})
    if component is not None and component.reply not in answer.reply:
        from api.domain.conversation_agent import AgentStep
        reply = answer.reply + '\n\n' + component.reply
        citations = tuple(dict.fromkeys((*answer.citations, *component.citations)))
        limit = next(item.max_length for item in AgentStep.model_fields['reply'].metadata
            if getattr(item, 'max_length', None) is not None)
        if len(reply) <= limit and len(citations) <= 8:
            answer = answer.model_copy(update={'reply': reply, 'citations': citations})
    from api.services.rental_source_quotation import carry_source_quotations
    return carry_source_quotations(original, answer, tools)


def finalize_task_turn(tools, draft=None, *, author_failed=False):
    """Single qualified lifecycle assessment/renderer, normal or TIMEOUT.

    Content helpers cannot authorize execution or decide task completion. The
    accepted task purpose and actual persisted observations choose one content
    plan here; ordinary evidence validators then check the complete payload.
    """
    from api.domain.conversation_agent import AgentStep
    from api.domain.rental_progressive import RentalGoalCompletion
    from api.services.conversation_agent import bind_execution_evidence, validate_answer
    from api.services.rental_source_facet_delivery import source_facet_delivery_complete
    from api.services.rental_task_lifecycle import digest
    tools._canonical_intake_delivery = None
    tools.source_verification_delivery = None
    tools._task_factual_component = None
    factual_component_rejection = None
    delivered_intake = None
    canonical_source_answer = False
    state, purpose = tools.task_state, tools.task_state.purpose
    v2 = state.version == 'rental-task-checkpoint-v2'
    compiler_blockers = state.execution_blockers if v2 else ()
    pending_goals = getattr(state, 'unresolved_goal_obligations', ()) if v2 else ()
    source_gap = (('你要求核对的广告尚未对应到可读取的已展示来源，因此暂时不能对它们作具体比较；这不会授权新搜索，也不代表房源不存在。'
        if chinese_response(tools) else
        'The advertisements requested for inspection are not bound to readable disclosed sources, so their specific comparison remains incomplete. This does not authorize a new search or establish that the homes do not exist.')
        if pending_goals else None)
    tools.task_delivery_projection = None
    control = getattr(state, 'accepted_control', None)
    control_receipt = (('已暂停新的找房搜索和路线查询。' if chinese_response(tools) else
        'New housing searches and route queries are paused.')
        if v2 and control is not None and control.action == 'pause' and state.search_paused else None)
    if purpose is None:
        from api.services.requirement_receipts import (
            has_saved_delta,
            requirement_receipt,
        )
        independent_requirements = bool(v2 and pending_goals and has_saved_delta(tools)
            and state.update_obligation and state.update_obligation.accepted
            and any(node.tool == 'preferences.propose' and node.status == 'succeeded'
                for node in state.nodes))
        if independent_requirements:
            answer = requirement_receipt(tools, incomplete=False)
            answer = bind_execution_evidence(answer, tools, search_paused=state.search_paused)
            validate_answer(answer, tools)
        elif control_receipt:
            # The owned current control succeeded even if model authorship did
            # not. Inspect only literal coverage of its already-bound occurrence;
            # never infer a second purpose or saved change from uncovered text.
            from api.domain.rental_followthrough import pause_control_spans
            start, end = control.span
            # Reuse the same binder's governing envelope (e.g. "I request:")
            # instead of misreporting its literal prefix as unfinished work.
            for _, envelope in pause_control_spans(tools.message):
                if envelope[0] <= start and end <= envelope[1]:
                    start, end = envelope
            remainder = (tools.message[:start] + tools.message[end:]).strip(' \t\r\n。，,.!！?？;；')
            incomplete = bool(remainder or pending_goals
                or (state.update_obligation and state.update_obligation.unresolved))
            answer = AgentStep(action='answer', intent='advise', reply=(
                ('若本轮还有其他请求，其完成情况尚未确认；未确认的需求修改不能视为已保存。'
                 if chinese_response(tools) else
                 'Any other requests in this turn remain unconfirmed; unconfirmed requirement changes must not be treated as saved.')
                if incomplete else control_receipt))
        elif author_failed:
            # No usable model proposal is a processing failure, not evidence
            # that the user omitted their goal. Do not ask them to repeat it or
            # manufacture saved facts, execution permission or absent inventory.
            answer = AgentStep(action='answer', intent='advise', reply=(
                '这次暂时没能处理你的请求，尚未形成可用结果，不能确认本轮条件已保存或任务已完成。'
                if chinese_response(tools) else
                'I could not process this request into a usable result. I cannot confirm that this turn’s requirements were saved or the task completed.'))
        else:
            answer = AgentStep(action='answer', intent='ask', reply=(
                '这次尚未确认你希望完成的任务，请说明要保存条件、继续比较，还是核对已有广告。'
                if chinese_response(tools) else 'Please clarify whether to save requirements, continue comparing, or inspect an existing advertisement.'))
        if source_gap:
            answer = answer.model_copy(update={'reply': answer.reply + ' ' + source_gap
                if author_failed or independent_requirements or control_receipt else source_gap})
        unresolved_changes = bool(v2 and state.update_obligation and state.update_obligation.unresolved)
        if independent_requirements and unresolved_changes:
            answer = answer.model_copy(update={'reply': answer.reply + (
                ' 本轮仍有部分需求调整未保存；上面已确认保存的条件保留，其他调整仍待核实。'
                if chinese_response(tools) else
                ' Some requirement changes remain unsaved; the confirmed changes above are retained, while other changes still require validation.')})
        if control_receipt and not answer.reply.startswith(control_receipt):
            answer = answer.model_copy(update={'reply': control_receipt + ' ' + answer.reply})
        return answer, state.model_copy(update={'completion': ()}), {'version':
            'rental-completion-v2' if v2 else 'rental-completion-v1',
            'status': 'partial' if independent_requirements else 'unknown',
            'missing': ((['model_understanding_available', 'accepted_task_purpose']
                if author_failed else ['accepted_task_purpose'])
                + (['unapplied_current_requirement_targets'] if unresolved_changes else [])), 'new_execution': False,
            'independent_pause_applied': bool(control_receipt),
            'independent_requirements_staged_for_final_commit': independent_requirements,
            'pending_goal_obligations': [{'kind': item.goal.kind, 'missing': list(item.missing),
                'execution_authorized': False} for item in pending_goals]}
    kinds = {goal.kind for goal in active_goals(tools)}
    answer = None
    from api.services.rental_task_lifecycle import effect_policy
    policy = effect_policy(tools) if v2 else None
    independent_communication = bool(policy and policy.communication_only
        and draft is not None and not author_failed)
    from api.services.rental_presentation import presentation_plan
    if (v2 and presentation_plan(tools).mixed_factual and not independent_communication
            and draft is not None and not author_failed):
        try:
            validate_answer(draft, tools, factual_component=True)
        except ValueError as exc:
            from api.services.conversation_agent import delivery_rejection_diagnostic
            factual_component_rejection = delivery_rejection_diagnostic(exc, stage='factual_component')
        else:
            tools._task_factual_component = draft
    from api.services.rental_source_verification import terminal_route_failure
    if independent_communication:
        # Pending effects cannot overwrite a valid independent response. Its
        # ordinary evidence/claim checks still run on the final composition.
        answer = draft
    elif policy and policy.suspended_goal_kinds and not (kinds - policy.suspended_goal_kinds - {'needs'}):
        from api.services.requirement_receipts import requirement_receipt
        answer = requirement_receipt(tools, incomplete=False)
        answer = answer.model_copy(update={'reply': answer.reply + ('\n\n请求的查询仍待执行；当前执行限制尚未解除。'
            if chinese_response(tools) else '\n\nThe requested queries remain pending under the current execution restrictions.')})
    elif 'owned_comparison' in kinds:
        from api.services.rental_advice_delivery import AdvicePresentationLimit
        from api.services.rental_owned_comparison import owned_source_comparison
        tools.owned_comparison_completion_attempted = True
        try:
            answer = owned_source_comparison(tools, allow_partial=True)
        except AdvicePresentationLimit:
            tools.task_state = tools.task_state.model_copy(update={'execution_blockers':
                tuple(dict.fromkeys((*tools.task_state.execution_blockers, 'ANSWER.SOURCE_PRESENTATION_LIMIT')))})
            state = tools.task_state
            compiler_blockers = state.execution_blockers if v2 else ()
            answer = blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT')
    elif 'source_inspection' in kinds:
        from api.services.rental_advice_delivery import AdvicePresentationLimit
        from api.services.rental_source_consultation import source_consultation_quote
        try:
            answer = source_consultation_quote(tools, search_paused=state.search_paused)
        except AdvicePresentationLimit:
            tools.task_state = tools.task_state.model_copy(update={'execution_blockers':
                tuple(dict.fromkeys((*tools.task_state.execution_blockers, 'ANSWER.SOURCE_PRESENTATION_LIMIT')))})
            state = tools.task_state
            compiler_blockers = state.execution_blockers if v2 else ()
            answer = blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT')
    elif 'source_browse' in kinds:
        from api.services.rental_progressive_gate import source_browse_ids
        from api.services.rental_source_browse import source_browse
        available = source_browse_ids(tools)
        ids = tuple(row.listing_id for row in getattr(tools.search_result, 'listings', ())
            if row.listing_id in available)
        answer = source_browse(tools, listing_ids=ids, search_paused=state.search_paused)
        canonical_source_answer = answer is not None
    elif 'personal_comparison' in kinds:
        if not readiness(tools).ready:
            answer = intake_answer(tools)
        elif v2 and set(compiler_blockers) & {'TASK.DESTINATION_UNRESOLVED', 'TASK.DESTINATION_SCOPE_UNRESOLVED'}:
            answer = blocked_answer(tools, 'RENTAL.DESTINATION_UNRESOLVED')
            clarification = current_destination_clarification(tools)
            if clarification is not None:
                delivered_intake = (clarification, answer.reply, 0)
        elif state.progressive and (state.progressive.action in {'verify_source', 'ask_user'}
                or terminal_route_failure(tools)):
            from api.services.rental_advice_delivery import AdvicePresentationLimit
            from api.services.rental_source_verification import (
                source_verification_projection,
            )
            try:
                projection = source_verification_projection(tools)
            except AdvicePresentationLimit:
                projection = None
                tools.task_state = tools.task_state.model_copy(update={'execution_blockers':
                    tuple(dict.fromkeys((*tools.task_state.execution_blockers, 'ANSWER.SOURCE_PRESENTATION_LIMIT')))})
                state = tools.task_state
                compiler_blockers = state.execution_blockers if v2 else ()
                answer = blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT')
            else:
                if projection is not None:
                    answer = projection.answer
                else:
                    from api.services.rental_progressive_gate import progressive_answer
                    answer = progressive_answer(tools, search_paused=state.search_paused)
            tools.source_verification_delivery = projection
        elif state.progressive and state.progressive.action == 'ask_user' and state.progressive.question:
            tools.delivered_progressive_question = state.progressive.question
            answer = AgentStep(action='answer', intent='ask', reply=state.progressive.question.text)
        else:
            from api.services.rental_advice_delivery import source_advice_projection
            from api.services.rental_evidence_preview import reference_summaries
            from api.services.rental_progressive_gate import presentation_ids
            measured = {item.row.listing_id for item in reference_summaries(tools)}
            from api.domain.rental_route_work import route_work_policy
            route_policy = route_work_policy(tools)
            candidates = tuple(key for key in presentation_ids(tools)
                if not route_policy.delivery_needs_route or key in measured)
            bound = min(goal.display_count for goal in active_goals(tools) if goal.kind == 'personal_comparison')
            # Ranking/eligibility are the existing single candidate producer;
            # this finalizer does not price or qualify normalized fields.
            rows = getattr(tools.search_result, 'listings', ())
            ids = tuple(row.listing_id for row in rows if row.listing_id in candidates)[:bound]
            if ids:
                from api.services.rental_advice_delivery import AdvicePresentationLimit
                try:
                    projection = source_advice_projection(tools, listing_ids=ids, search_paused=state.search_paused)
                except AdvicePresentationLimit:
                    projection = None
                    tools.task_state = tools.task_state.model_copy(update={'execution_blockers':
                        tuple(dict.fromkeys((*tools.task_state.execution_blockers, 'ANSWER.SOURCE_PRESENTATION_LIMIT')))})
                    state = tools.task_state
                    compiler_blockers = state.execution_blockers if v2 else ()
                    answer = blocked_answer(tools, 'ANSWER.SOURCE_PRESENTATION_LIMIT')
                else:
                    answer = projection.answer if projection else None
                tools.task_delivery_projection = projection
    elif 'explanation' in kinds:
        from api.services.rental_response_delivery import retained_response_answer
        answer = retained_response_answer(tools)
    elif kinds & {'factual', 'journey'} and draft is not None:
        answer = draft
    if answer is None and v2 and kinds <= {'needs'} and draft is not None:
        # The accepted model reply is still subjected to the common evidence
        # validator below. A successful save dependency cannot erase a useful
        # question from this same accepted understanding.
        answer = draft
    if answer is None and kinds <= {'needs'}:
        from api.services.requirement_receipts import requirement_receipt
        answer = requirement_receipt(tools, incomplete=False)
        if any(node.status == 'in_doubt' for node in state.nodes):
            answer = answer.model_copy(update={'reply': answer.reply + (
                '本次已预约操作的结果尚未确认，调整尚未完成，不会自动重发或把它当作已保存。'
                if chinese_response(tools) else
                ' The reserved operation has an unknown outcome. This change is incomplete; it is not automatically retried or treated as saved.')})
    contact = (contact_preparation_answer(tools, displayed_ids=answer.listing_ids if answer else ())
        if 'contact_preparation' in kinds else None)
    if contact is not None and answer is None:
        answer = contact
    if answer is None and 'personal_comparison' in kinds:
        answer = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
    if answer is None:
        answer = AgentStep(action='answer', intent='ask', reply=(
            '本次行程尚未完成。已取得的起终点和成功记录保留，租房条件没有因此修改；未核实的路线不能冒充可用行程。'
            if 'journey' in kinds and chinese_response(tools) else
            'This journey is incomplete. Acquired endpoints and successful records are retained without changing rental requirements; an unverified route is not an available itinerary.'
            if 'journey' in kinds else
            '本轮尚未完成你要求的核对或比较。已成功取得的记录和待办会保留；未核实的价格、条件或路线不当作符合。'
            if chinese_response(tools) else
            'The requested inspection or comparison is incomplete. Successful records and pending work are retained; unverified prices, restrictions or routes are not established matches.'))
    from api.services.rental_active_goals import pending_intake_question_ids
    if (v2 and (kinds & {'personal_comparison', 'source_browse'} or pending_intake_question_ids(tools)) and not state.search_paused
            and not readiness(tools).ready):
        question = intake_answer(tools)
        if kinds <= {'needs'}:
            # A validated intake answer owns the next missing-field question.
            # Do not concatenate an optional draft budget paraphrase: it can
            # be mistaken for an ad price and erase the continuation on reject.
            answer = question
            start = 0
        elif answer.reply == question.reply:
            start = 0
        elif canonical_source_answer:
            from api.services.rental_source_browse import is_canonical_source_browse
            # Reconstruct only the server auxiliary suffix in this same source
            # scope. A question inside an advertisement/draft is not proof.
            suffix = compose_task_auxiliaries(question.model_copy(update={
                'listing_ids': answer.listing_ids, 'citations': answer.citations}), tools)
            start = (len(answer.reply) - len(suffix.reply)
                if is_canonical_source_browse(answer, tools)
                and answer.reply.count(question.reply) == 1
                and answer.reply.endswith(suffix.reply) else None)
            # Ambiguous canonical source text stays unchanged, without a
            # continuation proof or an extra appended copy of the question.
        else:
            start = len(answer.reply) + 2
            answer = answer.model_copy(update={'reply': answer.reply + '\n\n' + question.reply})
        if start is not None:
            delivered_intake = (readiness(tools).next_requirement, question.reply, start)
    answer = compose_task_auxiliaries(answer, tools)
    rejection = None
    try:
        answer = bind_execution_evidence(answer, tools, search_paused=state.search_paused)
        validate_answer(answer, tools)
    except ValueError as exc:
        from api.services.conversation_agent import delivery_rejection_diagnostic
        rejection = delivery_rejection_diagnostic(exc, stage='task_finalizer')
        tools.task_delivery_projection = None
        tools.source_verification_delivery = None
        answer = blocked_answer(tools, 'RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED')
        validate_answer(answer, tools)
    successful_sources = tuple(key for key, value in tools.observations.items() if value.get('status') == 'succeeded')
    completed = []
    for index, entry in enumerate(active_goal_entries(tools)):
        goal = entry.goal
        missing = []
        if policy and goal.kind in policy.suspended_goal_kinds:
            missing.append('execution_suspended')
        if goal.kind == 'personal_comparison':
            from api.services.candidate_pool import comparison_delivery_status
            delivery = comparison_delivery_status(tools)
            if delivery.status != 'complete':
                missing.extend(delivery.missing_evidence or (delivery.reason,))
            if not readiness(tools).ready:
                missing.append('accepted_core_requirements')
            if not state.primary_listing_ids:
                missing.append('authorized_comparison_worklist')
            elif set(state.primary_listing_ids) - {*state.attempted_listing_ids, *state.excluded_listing_ids}:
                missing.append('remaining_authorized_comparisons')
            if not answer.listing_ids:
                missing.append('deliverable_qualified_comparison')
            if goal.requested_count and len(answer.listing_ids) < goal.requested_count:
                missing.append('requested_option_count_shortfall')
        elif goal.kind == 'source_browse':
            from api.services.rental_progressive_gate import source_browse_ids
            from api.services.rental_source_browse import is_canonical_source_browse
            if (not answer.listing_ids or not set(answer.listing_ids) <= source_browse_ids(tools)
                    or not is_canonical_source_browse(answer, tools)):
                missing.append('unqualified_current_source_examples')
            if len(answer.listing_ids) < goal.display_count:
                missing.append('requested_source_example_count_shortfall')
        elif goal.kind in {'source_inspection', 'owned_comparison'}:
            actual = {str(key) for source in answer.citations for key in tools.source_listing_ids.get(source, ())}
            if not goal.listing_ids or not set(goal.listing_ids) <= actual:
                missing.append('requested_owned_source_delivery')
            if goal.kind == 'owned_comparison' and len(goal.listing_ids) < 2:
                missing.append('second_disclosed_source_for_comparison')
            if not source_facet_delivery_complete(answer, tools):
                missing.append('complete_requested_source_facets')
            if goal.kind == 'source_inspection':
                from api.services.rental_source_consultation import (
                    source_question_delivery_complete,
                )
                if not source_question_delivery_complete(answer, tools):
                    missing.append('complete_requested_source_questions')
        elif goal.kind == 'explanation':
            from api.services.rental_response_delivery import is_retained_response
            from api.services.rental_source_consultation import (
                source_explanation_delivery_complete,
            )
            if not (is_retained_response(answer, tools)
                    or source_explanation_delivery_complete(answer, tools, goal)):
                missing.append('validated_retained_explanation')
        elif goal.kind == 'contact_preparation':
            if contact is None or contact.reply not in answer.reply:
                missing.append('source_free_contact_preparation')
        elif goal.kind == 'needs':
            # A staged typed patch is not yet advertised as committed; the proof
            # and UserTask update share the final transaction below.
            if tools.state.pending_clarifications:
                missing.append('unresolved_requirement_changes')
            if state.update_obligation and state.update_obligation.unresolved:
                missing.append('unapplied_current_requirement_targets')
            if (not (getattr(tools, '_eligibility_activation_goal_ids', ()) and state.update_obligation is None)
                    and not any(value.get('tool') == 'preferences.propose' and value.get('status') == 'staged_not_committed'
                    for value in tools.observations.values())):
                missing.append('validated_requirement_proposal')
        elif goal.kind == 'journey':
            sources = {handle for handle, value in tools.observations.items()
                if value.get('tool') == 'journey.plan' and value.get('status') == 'succeeded'
                and (value.get('verified_route') or value.get('measured_reference_route'))}
            references = {ref.source for ref in (*answer.travel_references, *answer.itinerary_references)}
            if not sources & set(answer.citations) & references:
                missing.append('validated_journey_delivery')
            if draft is None or author_failed:
                missing.append('authored_journey_answer')
            required_refs = answer.itinerary_references if goal.journey_detail == 'itinerary' else answer.travel_references
            if not sources & {ref.source for ref in required_refs}:
                missing.append('validated_journey_' + goal.journey_detail)
        elif draft is None or author_failed or (kinds != {'factual'} and not independent_communication
                and (tools._task_factual_component is None
                    or tools._task_factual_component.reply not in answer.reply
                    or not set(tools._task_factual_component.citations) <= set(answer.citations))):
            missing.append('authored_factual_answer')
        if goal.kind == 'factual' and goal.place_query is not None:
            sources = {handle for handle, value in tools.observations.items()
                if value.get('tool') == 'places.lookup' and value.get('query') == goal.place_query
                and value.get('status') == 'succeeded'
                and value.get('resolution_status') == 'resolved_reference'}
            if not sources & set(answer.citations):
                missing.append('validated_place_lookup_delivery')
        if rejection:
            missing.append('validated_final_delivery')
        completed.append(RentalGoalCompletion(goal_index=index, goal_id=entry.goal_id if v2 else None,
            status='partial' if missing else 'delivered', missing=tuple(missing),
            evidence_sources=successful_sources))
    from api.services.rental_refinement import refinement_requirement
    refinement = refinement_requirement(state.progressive)
    if refinement is not None and answer.reply == state.progressive.question.text:
        delivered_intake = (refinement, answer.reply, 0)
    tools._canonical_intake_delivery = (delivered_intake if delivered_intake is not None
        and answer.reply[delivered_intake[2]:delivered_intake[2] + len(delivered_intake[1])] == delivered_intake[1]
        else None)
    next_state = state.model_copy(update={'completion': tuple(completed), 'state_revision': state.state_revision + 1})
    status = ('partial' if compiler_blockers or pending_goals or any(item.missing for item in completed) else
        'needs_saved' if v2 and kinds <= {'needs'} else 'delivered')
    return answer, next_state, {'version': 'rental-completion-v2' if v2 else 'rental-completion-v1',
        'status': status,
        **({'scope': sorted(kinds), 'execution_blockers': list(compiler_blockers),
            'needs_saved_is_not_requested_business_completion': True,
            'retained_work': [{'goal_id': ref.goal_id, 'execution_authorized': any(
                entry.goal_id == ref.goal_id for entry in active_goal_entries(tools))}
                for ref in state.continued_work],
            'pending_goal_obligations': [{'kind': item.goal.kind, 'missing': list(item.missing),
                'execution_authorized': False} for item in pending_goals]} if v2 else {}),
        'goals': [item.model_dump(mode='json') for item in completed],
        'reply_sha256': digest(answer.model_dump(mode='json')), 'new_execution': False,
        'delivery_rejection': rejection,
        'factual_component_rejection': factual_component_rejection,
        'workflow_terminal_is_not_goal_completion': True}
