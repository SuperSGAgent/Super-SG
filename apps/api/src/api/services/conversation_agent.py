"""Bounded model-led consultation. Network calls never hold a DB write lock."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from api.commute.providers import RouteProviderError
from api.config import settings
from api.domain.conversation_agent import (
    AGENT_POLICY_VERSION,
    AgentStep,
    CheckCommute,
    CompareCommutes,
    FinalAnswer,
    LookupPlace,
    ReadHome,
    SearchHomes,
    UpdatePreferences,
    source_clauses,
)
from api.domain.journeys import PlanJourney
from api.domain.preferences import (
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
)
from api.domain.rental_advisor import AdvisorDecision
from api.domain.rental_need_changes import (
    ConversationWireStep,
    LegacyConversationWireStep,
)
from api.domain.workflows import WorkflowConflictError, WorkflowPhase
from api.enrichment.providers import AddressProviderError
from api.llm.contracts import LLMRuntimeError
from api.llm.diagnostics import validation_issues
from api.services.commutes import CommuteError
from api.services.conversation_context import load_conversation_context
from api.services.conversation_input_view import input_context_view
from api.services.conversation_metrics import encode_payload, timed
from api.services.conversation_tools import (
    ConversationTools,
    address_provider,
    model_state_view,
    state_identity,
)
from api.services.conversation_transport import (
    conversation_interaction,
    grounding_schema,
    json_step,
    native_enabled,
    native_step,
    native_tool_specs,
)
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import RentalPreferenceService
from api.services.workflows import RentalWorkflowService


def _owned_run(session, user_id, run_id, lease_owner):
    workflows = RentalWorkflowService(session)
    run = workflows.owned_run(user_id=user_id, run_id=run_id, lock=True)
    if run.status != "running" or run.lease_owner != lease_owner:
        raise WorkflowConflictError("workflow lease changed")
    if run.lease_expires_at is None or run.lease_expires_at <= datetime.now(UTC):
        raise WorkflowConflictError("workflow lease expired")
    return workflows, run


def bind_execution_evidence(answer, tools):
    """Backend owns provenance links, not the model's ability to copy source IDs."""
    if not set(answer.citations).issubset(tools.sources):
        raise ValueError("SOURCE_NOT_OBSERVED")
    route_sources = tuple(dict.fromkeys(
        ref.source for ref in (*answer.travel_references, *answer.itinerary_references, *answer.route_plans)
        if ref.source is not None
    ))
    if not set(route_sources).issubset(tools.sources):
        raise ValueError("SOURCE_NOT_OBSERVED")
    from api.services.route_comparison_evidence import bind_equivalent_reference_spans
    answer = bind_equivalent_reference_spans(answer, tools)
    # Aggregate observations unambiguously imply estimate presentation only.
    # Numeric/context/expiry validators still recompute and reject false claims.
    from api.commute.answer_contracts import RoutePlan
    plans = list(answer.route_plans)
    planned = {p.source for p in plans}
    for ref in answer.travel_references:
        if (ref.source and ref.source not in planned and ref.kind in {"route_mean", "route_median"}
                and ref.metric == "total" and ref.itinerary_index is None
                and tools.observations.get(ref.source, {}).get("route", {}).get("comparison", {}).get("option_count", 0) > 1):
            plans.append(RoutePlan(source=ref.source, purpose="estimate"))
            planned.add(ref.source)
    if len(plans) > 3:
        raise ValueError("ANSWER.TOO_MANY_ROUTE_PLANS")
    answer = answer.model_copy(update={"route_plans": tuple(plans)})
    selected = set(answer.listing_ids)
    actual = [source for source, ids in tools.source_listing_ids.items() if ids & selected]
    return answer.model_copy(update={"citations": tuple(dict.fromkeys((*answer.citations, *route_sources, *actual)))})


def validate_answer(answer, tools):
    from api.domain.cooking_need import validate_cooking_transition
    validate_cooking_transition(getattr(tools, "original", tools.state), tools.state, getattr(tools, "message", ""))
    from api.commute.answer_validation import validate_travel_answer
    values = {v.field.value: v.value for v in tools.state.values}
    validate_travel_answer(answer, tools, accepted_goal=values.get("commute.max_minutes"),
                           identity=state_identity(tools.state))
    if answer.listing_ids:
        if tools.search_result is None or tools.search_identity != state_identity(tools.state):
            raise ValueError("SEARCH_CURRENT_PREFERENCES_FIRST")
        available = {r.listing_id: r for r in tools.search_result.listings}
        if not set(answer.listing_ids).issubset(available):
            raise ValueError("LISTING_NOT_OBSERVED")
        if not set(answer.listing_ids).issubset(tools.observed_listing_ids):
            raise ValueError("LISTING_NOT_SHOWN_TO_MODEL")
        if not answer.citations:
            raise ValueError("LISTING_SOURCE_REQUIRED")
        cited_listings = set().union(*(tools.source_listing_ids.get(c, set()) for c in answer.citations))
        if not set(answer.listing_ids).issubset(cited_listings):
            raise ValueError("LISTING_SOURCE_MISMATCH")
        # Asking a question or giving advice may legitimately reference an
        # observed candidate. Conversation intent and shortlist presentation
        # are separate; a display label must not roll back valid requirements.
        if answer.intent == "recommend":
            if any(tools.decision(available[i]).automatic_route == "excluded_known_conflict" for i in answer.listing_ids):
                raise ValueError("KNOWN_RENTAL_CONFLICT_USE_EXPLICIT_INSPECTION")
            if tools.state.pending_clarifications or any(n.status == "unverified" for n in tools.notes.values()):
                raise ValueError("UNVERIFIED_REQUIREMENTS_USE_PREVIEW")
            if any(available[i].advisor_group != "primary" for i in answer.listing_ids):
                raise ValueError("NOT_FULLY_QUALIFIED_USE_PREVIEW")
    elif answer.intent == "recommend":
        raise ValueError("SELECT_OBSERVED_CANDIDATES")
    from api.services.rental_completion import completion_gap
    gap = completion_gap(answer, tools)
    if gap:
        raise ValueError(gap)
    if answer.intent == "no_suitable_candidates" and (
        tools.search_result is None or tools.search_identity != state_identity(tools.state)
        or any(r.advisor_group in {"primary", "alternative"} for r in tools.search_result.listings)
    ):
        raise ValueError("NO_RESULTS_REQUIRES_CURRENT_EMPTY_SEARCH")


def run_conversation_turn(*, session_factory, runtime_class, release, prepared,
                          user_id, task_id, message_id, message, run_id, lease_owner,
                          permissions):
    started = perf_counter()
    phases = []
    compact = release.policy.get("conversation_prompt_payload_mode") == "compact_schema_v1"
    def encode(payload):
        return encode_payload(payload, compact=compact)
    native = native_enabled(release)
    allow_commute = release.policy.get("conversation_route_tool_enabled") is True
    interaction = conversation_interaction(allow_commute).model_dump(mode="json")
    wire_model = ConversationWireStep if allow_commute else LegacyConversationWireStep
    with timed(phases, "context_database"), session_factory.begin() as session:
        context = load_conversation_context(session, user_id=user_id, task_id=task_id)
        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
        workflows.transition(run, WorkflowPhase.VALIDATING, reason=AGENT_POLICY_VERSION)
        deadline = run.deadline_at
        max_tools = run.max_tool_calls
        workflows.append_event(run, "agent.started", {"policy": AGENT_POLICY_VERSION,
            "context_version": context.version, "protocol": "native_tools" if native else "typed_action_json",
            "entry_contract": "unified-task-chat-v1", "model": release.primary.model,
            "membership_authorized": release.primary.membership_authorized,
            "current_user_message": message, "client_message_id": message_id,
            "max_model_calls": settings.RENTAL_AGENT_MAX_MODEL_CALLS})
    tools = ConversationTools(context, message=message, message_id=message_id, user_id=user_id, task_id=task_id, allow_commute=allow_commute)
    # Endpoint/release role authorization and configurable prompt roles stay intact.
    # Disable implicit transport fallback so every call remains in this loop's budget.
    bounded_release = replace(release, fallback=None)
    runtime = runtime_class(bounded_release)
    from api.commute.capabilities import route_capabilities
    from api.domain.requirement_semantics import singapore_today
    messages = [{"role": "system", "content": encode({
        "singapore_date": singapore_today().isoformat(),
        "response_language": "Chinese" if any("\u3400" <= ch <= "\u9fff" for ch in message) else "English",
        "fact_authority": {"advertisements": "reported_not_currently_verified",
                           "numeric_travel": "only_accepted_goal_or_successful_route_with_exact_reference",
                           "route_freshness": "Use server freshness_at_read and timezone-aware expires_at, not date-only comparison. Current routes are usable reference evidence, not proof of doorstep compliance."},
        "interaction_contract": interaction,
        "context": input_context_view(context.model_dump(mode="json")),
        "current_source_clauses": list(enumerate(source_clauses(message))),
        **({} if native else {"response_schema": wire_model.model_json_schema()}),
    })}, *context.recent_dialogue, {"role": "user", "content": message}]
    # Context carries paired dialogue separately; avoid sending it twice.
    first_context = json.loads(messages[0]["content"])
    first_context["context"].pop("recent_dialogue", None)
    first_context["context"]["preferences"] = model_state_view(context.preferences)
    messages[0]["content"] = encode(first_context)
    current_message_index = len(messages) - 1
    def observation(payload, call_id=None):
        encoded = encode(payload)
        messages.append({"role": "tool", "tool_call_id": call_id, "content": encoded}
                        if native and call_id else {"role": "user", "content": encoded})

    from api.domain.rental_followthrough import rental_search_control
    control = rental_search_control(message)
    search_paused = control == "pause" or (context.search_paused and control != "resume")
    paused_this_turn = control == "pause"
    calls_used = token_total = tools_used = 0
    model_name = release.primary.model
    answer = None
    errors = []
    rejected_update = False
    answer_requires_review = False
    selection_closure_used = False
    comparison_pool_ids = set()
    place_repairs = set()
    goal_blocked_reason = None
    route_service_blocked = False
    configured = max(1, min(settings.RENTAL_AGENT_MAX_MODEL_CALLS, 6))
    max_calls = min(configured, int(release.policy.get("conversation_max_calls_per_turn")
        or (release.policy.get("max_calls_per_turn", 1) if release.managed else configured)))
    # Reserve one final grounding pass. Early answers leave room for a bounded
    # correction; a four-tool path still needs its own answer before review.
    planning_calls = max(1, max_calls - 1)
    for index in range(planning_calls):
        remaining = (deadline - datetime.now(UTC)).total_seconds()
        if remaining < 1 or token_total >= settings.RENTAL_AGENT_MAX_TOTAL_TOKENS:
            errors.append("AGENT.BUDGET_EXHAUSTED")
            break
        if tools.context_reset and current_message_index > 1:
            messages = [messages[0], *messages[current_message_index:]]
            current_message_index = 1
        packet = json.loads(messages[0]["content"])
        packet["singapore_datetime"] = datetime.now(ZoneInfo("Asia/Singapore")).isoformat()
        packet["context"]["preferences"] = model_state_view(tools.state)
        packet["context"]["search_paused"] = search_paused
        from api.domain.rental_followthrough import source_consultation_requested
        packet["context"]["paused_source_consultation"] = {
            "allowed": search_paused and bool(tools.historical_listing_ids) and source_consultation_requested(message),
            "scope": "Only read owned historical source IDs requested now; no new discovery/routes and no resumption."}
        from api.domain.rental_dialogue import rental_dialogue_policy
        packet["rental_dialogue_policy"] = rental_dialogue_policy(tools.state).model_dump(mode="json")
        from api.services.rental_completion import readiness
        packet["rental_readiness"] = readiness(tools).model_dump(mode="json")
        packet["rental_goal_execution"] = (
            "For personalized housing, first accept budget and occupant count (or explicit flexibility). "
            "A destination must be resolved before choosing homes. If a school/department is not usable, "
            "call places.lookup with the original name and a grounded full-name proposal, then search. "
            "Do not ask for a teaching building merely for precision. Compare current selected IDs' "
            "commutes before displaying personalized choices. Preview is not an exemption. "
            "If work is blocked, state the actual missing step without pushing unmeasured homes.")
        from api.domain.cooking_need import quoted_cooking_minimum
        packet["current_cooking_minimum_report"] = quoted_cooking_minimum(message)
        packet["requirement_update_instruction"] = "An explicit cooking downgrade must submit cooking_minimum with its current literal quote, even when cooking_required stays true. Do not claim a change not in accepted state. Initial scope without budget: ask one useful question; skip inventory/routes unless user expressly requests an open-budget preview. Factual/hypothetical questions do not authorize search or edits."
        from api.services.candidate_pool import assessment
        pool = assessment(tools)
        packet["candidate_pool_assessment"] = pool.model_dump(mode="json") if pool else None
        packet["route_capabilities"] = route_capabilities(tools.state, admitted=allow_commute)
        from api.domain.reference_dialogue import reference_dialogue_policy
        packet["reference_dialogue_policy"] = reference_dialogue_policy(tools.state, tools.observations).model_dump(mode="json")
        packet["context"]["journey"] = tools.journey.model_dump(mode="json") if tools.journey else None
        packet["context"]["notes"] = [n.model_dump(mode="json") for n in tools.notes.values()
                                      if n.status == "unverified"]
        if tools.context_reset:
            packet["context"]["historical_candidate_refs"] = []
            packet["context_reset_this_turn"] = True
        if not native:
            packet["response_schema"]=grounding_schema(FinalAnswer if index == planning_calls - 1 else wire_model,
                sources=tools.sources, listing_ids=tools.observed_listing_ids)
        packet["valid_citation_handles"]=list(tools.sources)
        packet["execution_budget"] = {
            "model_steps_remaining": planning_calls - index,
            "tool_calls_remaining": max_tools - tools_used,
            "last_step_must_answer": index == planning_calls - 1,
        }
        messages[0]["content"] = encode(packet)
        calls_used += 1
        with session_factory.begin() as session:
            workflows, run = _owned_run(session, user_id, run_id, lease_owner)
            workflows.append_event(run, "agent.phase", {"stage": "model", "step": calls_used})
        try:
            timeout = max(0.1, min(settings.LLM_TIMEOUT_SECONDS, remaining - 0.5))
            native_message, tool_call_ids = None, []
            with timed(phases, "model_generate_and_parse", step=index + 1):
                if native:
                    last = index == planning_calls - 1
                    generated = runtime.generate_tools(role="rental_intake", prompt_role="rental_conversation_native",
                        messages=messages, tools=native_tool_specs(final_only=last,allow_commute=allow_commute,
                            observed_sources=tools.sources,observed_listing_ids=tools.observed_listing_ids),
                        tool_choice={"type": "function", "function": {"name": "respond"}} if last else "required",
                        max_output_tokens=800, temperature=0, timeout_seconds=timeout)
                    step, native_message, tool_call_ids = native_step(generated.generation, message=message,preference_state=tools.state,pending_input=context.pending_input)
                else:
                    generated = runtime.generate_structured(role="rental_intake", prompt_role="rental_answer_review" if index == planning_calls - 1 else "rental_conversation",
                        messages=messages, response_model=FinalAnswer if index == planning_calls - 1 else wire_model, schema_name="rental_agent_action",
                        max_output_tokens=800, temperature=0, timeout_seconds=timeout)
                    step = (AgentStep(action="answer", **generated.value.model_dump()) if isinstance(generated.value, FinalAnswer)
                            else json_step(generated, message=message,preference_state=tools.state,pending_input=context.pending_input))
                    native_message = {"role": "assistant", "content": generated.value.model_dump_json()}
            usage = generated.generation.usage
            model_name = generated.generation.model
            token_total += usage.total_tokens or len(json.dumps(messages)) // 2 + len(generated.generation.content) // 2
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.record_model_result(run, model=model_name, fallback_used=False,
                    usage={"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                           "total_tokens": usage.total_tokens})
                workflows.append_event(run, "agent.proposed", {"step": index + 1,
                    "action": step.action, "calls": [c.model_dump(mode="json") for c in step.calls],
                    "intent": step.intent, "listing_ids": [str(i) for i in step.listing_ids],
                    "reply": step.reply, "transport_message": native_message,
                    "travel_references": [v.model_dump(mode="json") for v in step.travel_references]})
        except LLMRuntimeError as exc:
            errors.append(exc.code.value)
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                if exc.generation is not None:
                    usage = exc.generation.usage
                    token_total += usage.total_tokens or len(json.dumps(messages)) // 2
                    workflows.record_model_result(run, model=exc.generation.model, fallback_used=False,
                        usage={"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                               "total_tokens": usage.total_tokens})
                workflows.append_event(run, "agent.model_failed", {"code": exc.code.value,
                    "issues": list(exc.validation_issues), "step": index + 1,
                    "unverified_completion": exc.generation.content if exc.generation is not None else None})
            from api.services.conversation_input_view import first_timeout_retry_allowed
            if (release.policy.get("conversation_review_mode") == "on_rejection"
                and first_timeout_retry_allowed(step=index, code=exc.code.value,
                    has_generation=exc.generation is not None, tools_used=tools_used,
                    calls_used=calls_used, max_calls=max_calls,
                    seconds_remaining=(deadline - datetime.now(UTC)).total_seconds())):
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.first_timeout_recovery", {
                        "uses_existing_call_and_deadline_budget": True, "tools_replayed": False})
                continue
            if exc.code.value != "LLM.MALFORMED_RESPONSE":
                break
            messages.append({"role": "user", "content": json.dumps({"protocol_error":
                exc.code.value, "issues": list(exc.validation_issues), "instruction":
                ("Correct the native tool arguments using the declared schema and the precise issue paths. Use the declared named business parameters of update_requirements, not database operations. No edits or tools were executed."
                 if native else "Return a valid conversation action with the declared named business parameters, not database patch operations. No edits or tools were executed.")})})
            continue
        messages.append(native_message if native_message is not None else
                        {"role": "assistant", "content": step.model_dump_json()})
        selection_closure = False
        if step.action == "answer" and step.listing_ids:
            from api.services.rental_completion import intake_answer, readiness
            admission = readiness(tools)
            if not admission.ready and not admission.explicit_browsing and not tools.search_is_partial:
                step = intake_answer(tools)
        if step.action == "answer" and calls_used < max_calls and tools_used < max_tools and token_total + 6000 < settings.RENTAL_AGENT_MAX_TOTAL_TOKENS and (deadline - datetime.now(UTC)).total_seconds() >= 15:
            from api.services.selection_commutes import selected_comparison_call
            closure_call = selected_comparison_call(step, tools)
            if closure_call is not None:
                # Use the existing reserved final-author call after measuring the
                # observed comparison pool before final selection. The original
                # draft remains a lead, not a frozen recommendation. No new quota.
                answer, answer_requires_review = step, True
                step = AgentStep(action="tools", calls=(closure_call,))
                selection_closure = selection_closure_used = True
                comparison_pool_ids = set(step.calls[0].listing_ids) | set(answer.listing_ids)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.selected_commute_closure", {
                        "selected_ids": [str(i) for i in closure_call.listing_ids],
                        "draft_ids": [str(i) for i in answer.listing_ids],
                        "selection_policy": "bounded_observed_comparison_pool_v1",
                        "uses_existing_tool_and_model_budget": True,
                    })
        if step.action == "answer":
            from api.services.rental_completion import blocked_answer, completion_gap
            gap = completion_gap(step, tools)
            if (gap and tools.search_result is not None
                    and tools.search_identity == state_identity(tools.state)
                    and set(step.listing_ids) <= tools.observed_listing_ids):
                goal_blocked_reason = gap
                step = blocked_answer(tools, gap)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.rental_goal_incomplete", {
                        "reason": gap, "displayed_listing_ids": [], "new_calls": False})
            try:
                with timed(phases, "answer_validation"):
                    step = bind_execution_evidence(step, tools)
                    validate_answer(step, tools)
            except ValueError as exc:
                errors.append(str(exc))
                if calls_used < max_calls:
                    # A reserved final review can correct draft metadata/prose;
                    # only its verified final selection is allowed to commit.
                    answer = step
                    answer_requires_review = True
                    break
                messages.append({"role": "user", "content": json.dumps({"answer_rejected": str(exc),
                    "instruction": "Correct the answer using observed sources/current state; no state was committed."})})
                continue
            answer = step
            break
        if index == planning_calls - 1 and not selection_closure:
            errors.append("AGENT.ANSWER_BUDGET_EXHAUSTED")
            break
        from api.domain.rental_followthrough import (
            explicit_save_only,
            valid_resume_quote,
        )
        for proposal in step.calls:
            if isinstance(proposal, UpdatePreferences) and explicit_save_only(proposal.save_only_quote, message):
                search_paused = paused_this_turn = True
            elif (isinstance(proposal, UpdatePreferences) and not paused_this_turn
                    and valid_resume_quote(proposal.resume_search_quote, message)):
                search_paused = False
        pending_calls = list(step.calls)
        intake_deferred = False
        for call_index, call in enumerate(pending_calls):
            call_id = tool_call_ids[call_index] if native and not selection_closure and call_index < len(tool_call_ids) else None
            from api.services.rental_completion import readiness
            admission = readiness(tools)
            if (isinstance(call, (SearchHomes, CheckCommute, CompareCommutes)) and not search_paused
                    and not rejected_update and not errors
                    and not admission.ready and not admission.explicit_browsing):
                intake_deferred = True
                observation({"tool_skipped": "RENTAL.INTAKE_REQUIRED",
                    "missing_fields": [f.value for f in admission.missing_fields],
                    "instruction": "No inventory was searched. Ask the missing budget or occupant count; validated edits remain staged."}, call_id)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.intake_required", {
                        "tool_executed": False, "missing_fields": [f.value for f in admission.missing_fields]})
                continue
            from api.services.selection_commutes import detail_slot_comparison
            reserved_comparison = detail_slot_comparison(call, step, tools,
                tools_remaining=max_tools - tools_used,
                seconds_remaining=(deadline - datetime.now(UTC)).total_seconds(),
                tokens_remaining=settings.RENTAL_AGENT_MAX_TOTAL_TOKENS - token_total,
                remaining_calls=pending_calls[call_index + 1:],
                control_allows_work=not (search_paused or rejected_update or errors)
                    and calls_used < max_calls)
            if reserved_comparison is not None:
                observation({"tool_skipped": "DETAIL.DEFERRED_FOR_COMMUTE_COMPARISON",
                    "listing_id": str(call.listing_id),
                    "instruction": "This optional detail was not executed. Current source cards remain available. The last registered tool slot is reserved for actual commute comparison, not extra calls."}, call_id)
                if reserved_comparison not in pending_calls[call_index + 1:]:
                    pending_calls.append(reserved_comparison)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.optional_detail_deferred", {
                        "listing_id": str(call.listing_id),
                        "reason": "preserve_existing_commute_slot", "tool_executed": False})
                continue
            if tools_used >= max_tools or (deadline - datetime.now(UTC)).total_seconds() < 0.5:
                errors.append("AGENT.TOOL_BUDGET_EXHAUSTED")
                observation({"tool_error": "AGENT.TOOL_BUDGET_EXHAUSTED"}, call_id)
                continue
            tools_used += 1
            source_id = f"source-{tools_used}"
            name = "preferences.propose" if isinstance(call, UpdatePreferences) else call.tool
            if (search_paused and isinstance(call, (SearchHomes, ReadHome, CheckCommute, CompareCommutes))
                    and not tools.paused_source_read_allowed(call)):
                observation({"tool_skipped":"HOUSING.EXPLICITLY_PAUSED","instruction":"Keep pause for ordinary edits. To resume an explicit current discovery request, submit update_requirements with its exact resume_search_quote. Explicit old-ad consultation may read only owned historical IDs; it does not resume search."}, call_id)
                continue
            if isinstance(call, (CheckCommute, CompareCommutes, PlanJourney)) and not allow_commute:
                code = "TOOL.ROUTE_NOT_ADMITTED_BY_RELEASE"
                errors.append(code)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.tool_skipped", {"tool":name,"code":code})
                observation({"tool_error":code,"instruction":"This release has no route capability. Do not claim a query or numeric route result."},call_id)
                continue
            if rejected_update and isinstance(call, (SearchHomes, ReadHome, CheckCommute, CompareCommutes)):
                code = "PREFERENCES.REJECTED_UPDATE_BLOCKS_DEPENDENT_SEARCH"
                errors.append(code)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.tool_skipped", {"tool": name, "code": code})
                observation({"tool_error": code, "instruction":
                    "Correct the rejected requirement update before searching. Independent factual place questions may still be answered."}, call_id)
                continue
            try:
                parameters = tools.parameters(call)
            except ValueError as exc:
                if isinstance(call, UpdatePreferences):
                    rejected_update = True
                code = "TOOL.INVALID_TYPED_PROPOSAL"
                issues = list(validation_issues(exc, PreferencePatch)) if isinstance(exc, ValidationError) else [{"reason": str(exc)}]
                errors.append(code)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.tool_rejected", {"tool": name, "code": code, "issues": issues})
                instruction = (
                    "The destination value is not grounded in the user text. Copy an exact current user place/address span; do not translate it, add a country or copy a geocoded canonical name. For refinement only, the exact saved SAME-field name plus one space may prefix a current literal detail. Reissue only the corrected update first. No change was staged; dependent reads were not executed. Do not claim the rejected change was saved."
                    if str(exc) == "ENTITY_VALUE_REQUIRES_USER_LITERAL"
                    else "Correct parameter types; no change was staged."
                )
                observation({"tool_error": code, "issues": issues,
                    "instruction": instruction}, call_id)
                continue
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                tool = workflows.authorize_tool(run, tool_name=name,
                    proposal_id=f"agent-{index}-{tools_used}", parameters=parameters,
                    permissions=permissions, expected_preference_revision=prepared.state.revision)
                tool_id = tool.id
            route_state_before = (dict(tools.route_refs), tools.search_result,
                                  tools.search_request, tools.search_identity,
                                  set(tools.observed_listing_ids), tools.search_is_partial)
            try:
                # Read-only DB session, no row locks. Provider calls use fixed endpoint.
                with timed(phases, "tool_database_and_provider", tool=name), session_factory() as session:
                    if isinstance(call, CompareCommutes):
                        # Leave the existing final-author reserve intact. A short
                        # batch returns explicit unchecked IDs, not extra time.
                        tools.comparison_seconds_budget = max(0, min(15,
                            (deadline - datetime.now(UTC)).total_seconds() - 12))
                    result = tools.execute(call, session=session, provider=address_provider())
            except (PreferencePatchError, ValueError, AddressProviderError, RouteProviderError, CommuteError) as exc:
                code = exc.code if isinstance(exc, (AddressProviderError, RouteProviderError, CommuteError)) else (
                    exc.issue["reason"] if isinstance(exc, PreferencePatchError) else str(exc))
                errors.append(code)
                result = {"status": "failed", "code": code,
                    "issues": [exc.issue] if isinstance(exc, PreferencePatchError) else [],
                    "accepted_preferences": model_state_view(tools.state),
                    "instruction": "This update was REJECTED entirely. Correct only the rejected proposal using the original user text before searching. Do not replace a rejected update with an unrelated lookup or search using missing requirements. Never invent a numeric target from a qualitative preference. If uncertain, answer what can be answered and ask one focused question."}
                if code == "NOTE_QUOTE_NOT_GROUNDED":
                    result["instruction"] = "The note strings were paraphrases, not exact user quotations. Use top-level note_clauses with current source-clause indexes instead of notes. Re-propose the SAME valid operations with literal note references; do not ask the user to repeat clear requirements. No changes from this proposal were staged."
                elif isinstance(call, (CheckCommute, CompareCommutes, PlanJourney)):
                    result["instruction"] = "The route check failed. Existing requirements are unchanged. Do not fabricate minutes, endpoints or provider success; explain the specific unavailable evidence and continue what is safe."
                elif isinstance(call, ReadHome):
                    result["instruction"] = (
                        "This detail read failed, NOT the saved requirements or an external website. "
                        "Run listings.search using accepted current preferences, then read a returned ID "
                        "within the remaining budget. Do not erase historical advertisement claims; "
                        "distinguish them from current availability and owner confirmation.")
            if isinstance(call, UpdatePreferences):
                rejected_update = result["status"] == "failed"
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                from api.persistence.models import RentalWorkflowToolRun
                tool = session.get(RentalWorkflowToolRun, tool_id)
                if isinstance(call, ReadHome) and tools.search_request is not None:
                    workflows.append_event(run, "agent.detail_search_binding", {
                        "tool_run_id": str(tool_id), "listing_id": str(call.listing_id),
                        "executed_criteria": tools.search_request.model_dump(mode="json"),
                        "search_matches_staged_state": tools.search_identity == state_identity(tools.state),
                        "detail_status": result["status"],
                    })
                from api.services.conversation_tool_deadlines import (
                    bounded_route_result,
                )
                bounded_result = bounded_route_result(run, tool, result)
                if bounded_result is not result:
                    (tools.route_refs, tools.search_result, tools.search_request,
                     tools.search_identity, tools.observed_listing_ids, tools.search_is_partial) = route_state_before
                    errors.append(bounded_result["code"])
                    if isinstance(call, CheckCommute):
                        bounded_result["listing"] = {"listing_id": str(call.listing_id)}
                        bounded_result["reason"] = bounded_result["code"]
                result = bounded_result
                if result["status"] == "failed":
                    workflows.fail_sync_tool(run, tool, code=result["code"])
                else:
                    for child_index, child in enumerate(result.get("route_observations", [])):
                        child["source_id"] = f"{source_id}-route-{child_index + 1}"
                    workflows.succeed_sync_tool(run, tool, result=result,
                        result_preference_revision=tools.state.revision)
                    if isinstance(call, UpdatePreferences) and call.resume_search_quote:
                        workflows.append_event(run, "agent.execution_control", {
                            "action": "resume", "quote": call.resume_search_quote,
                            "source_message_id": message_id, "not_a_need_value": True})
                    tools.sources[source_id] = {"tool": name, "tool_run_id": str(tool_id),
                        "authority": "user_report" if isinstance(call, UpdatePreferences) else "retrieved_source"}
                    rows = [*result.get("listings", []), *result.get("candidate_index", []),
                            *result.get("exploration_candidates", [])]
                    if result.get("listing"):
                        rows = [result["listing"]]
                    tools.source_listing_ids[source_id] = {UUID(r["listing_id"]) for r in rows}
            # Child measurements retain individual evidence identities within one persisted batch.
            for child_index, child in enumerate(result.get("route_observations", [])):
                child_id = f"{source_id}-route-{child_index + 1}"
                child["source_id"] = child_id
                tools.sources[child_id] = {"tool": "commute.check", "tool_run_id": str(tool_id), "authority": "retrieved_source"}
                tools.source_listing_ids[child_id] = {UUID(child["listing"]["listing_id"])}
                tools.observations[child_id] = {"tool": "commute.check", **child}
            from api.services.conversation_tool_view import model_tool_view
            model_result = model_tool_view(result) if compact else result
            observation({"tool_result_data": {"source_id": source_id, "tool": name, **model_result}}, call_id)
            tools.observations[source_id] = {"tool": name, **result}
            if (isinstance(call, ReadHome) and result.get("status") == "failed"):
                # Sibling detail proposals share the same current-search
                # prerequisite. Feed the failure back before authorizing more.
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.dependent_calls_skipped", {
                        "reason": result.get("code"),
                        "remaining": len(pending_calls) - call_index - 1})
                break
            if (isinstance(call, UpdatePreferences) and result.get("status") == "staged_not_committed"
                    and tools.context_reset):
                search_paused = paused_this_turn
            if (isinstance(call, UpdatePreferences) and result.get("status") == "staged_not_committed"
                    and len(step.calls)==1
                    and context.recent_dialogue and not search_paused and not errors
                    and rental_dialogue_policy(tools.state).automatic_comparison_ready
                    and (readiness(tools).ready or readiness(tools).explicit_browsing)
                    and tools_used < max_tools and calls_used < max_calls
                    and (deadline-datetime.now(UTC)).total_seconds()>=12):
                pending_calls.append(SearchHomes(tool="listings.search"))
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session,user_id,run_id,lease_owner)
                    workflows.append_event(run,"agent.followthrough_search",{"reason":"clarification_updates_existing_housing_task","same_registered_tools_and_budget":True})
            if (isinstance(call, SearchHomes) and result.get("status") == "succeeded"
                    and tools_used + len(pending_calls) - call_index - 1 < max_tools
                    and calls_used < max_calls
                    and token_total + 6000 < settings.RENTAL_AGENT_MAX_TOTAL_TOKENS
                    and (deadline - datetime.now(UTC)).total_seconds() >= 20
                    and not any(isinstance(c, CompareCommutes) for c in pending_calls[call_index + 1:])):
                # Prepare factual comparisons BEFORE the next model selects a
                # recommendation. Execute through the same registered/owned tool
                # path, counting against the same turn and provider budgets.
                from api.services.selection_commutes import selected_comparison_call
                pool_call = selected_comparison_call(AgentStep(action="answer", reply="Prepare comparison pool", intent=step.intent), tools)
                if pool_call is not None:
                    pending_calls.append(pool_call)
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.candidate_pool_prepared", {
                            "listing_ids": [str(i) for i in pool_call.listing_ids],
                            "policy": "bounded_observed_comparison_pool_v1",
                            "same_registered_tool_and_original_budget": True})
                elif ((result.get("destination_resolution") or {}).get("status") == "not_resolved"
                        and tools.search_request
                        and len(tools.search_request.destination_anchors) == 1
                        and tools.search_request.destination_anchors[0] not in place_repairs
                        and readiness(tools).ready and not readiness(tools).explicit_browsing
                        and tools_used + len(pending_calls) - call_index - 1 < max_tools - 1
                        and not any(isinstance(c, LookupPlace) for c in pending_calls[call_index + 1:])):
                    destination = tools.search_request.destination_anchors[0]
                    place_repairs.add(destination)
                    pending_calls.append(LookupPlace(tool="places.lookup", query=destination))
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.shared_destination_repair", {
                            "query": destination, "same_registered_tool_and_budget": True})
            from api.services.rental_completion import destination_lookup_applies
            if (isinstance(call, LookupPlace) and result.get("resolution_status") == "resolved_reference"
                    and ((tools.search_result is not None and tools.search_identity is None)
                        or (tools.patch.operations and destination_lookup_applies(tools.state, call.query)))
                    and not search_paused and not rejected_update and not errors
                    and readiness(tools).ready and tools_used < max_tools
                    and (deadline - datetime.now(UTC)).total_seconds() >= 12
                    and not any(isinstance(c, SearchHomes) for c in pending_calls[call_index + 1:])):
                pending_calls.append(SearchHomes(tool="listings.search"))
            if isinstance(call, CompareCommutes) and result.get("blocked_reason"):
                route_service_blocked = True
            if (isinstance(call, CompareCommutes) and result.get("status") == "succeeded"
                    and not result.get("blocked_reason")):
                # A successful route is not a completed housing comparison.
                # At most one extra discovery batch uses the ORIGINAL budget;
                # retain the final author reserve and never replay attempted IDs.
                pool_state = assessment(tools)
                from api.services.candidate_pool import exploration_gate
                gate = exploration_gate(pool_state, extended=tools.exploration_extended,
                    tools_remaining=max_tools - tools_used,
                    seconds_remaining=(deadline - datetime.now(UTC)).total_seconds(),
                    tokens_remaining=settings.RENTAL_AGENT_MAX_TOTAL_TOKENS - token_total,
                    final_author_available=calls_used < max_calls,
                    control_allows_work=not (search_paused or rejected_update or errors)
                        and call_index == len(pending_calls) - 1)
                if gate.action == "advance":
                    tools.exploration_extended = True
                    # New shortlist cards carry the newly exposed source IDs;
                    # then the existing search follow-through measures them.
                    pending_calls.append(SearchHomes(tool="listings.search", offset=min(12, len(tools.search_result.listings))))
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.rental_exploration_advanced", {
                            "reason": "insufficient_comparable_reference_options",
                            "original_budget_only": True})
                elif pool_state:
                    tools.exploration_stop_reason = gate.reason
        if intake_deferred and not rejected_update and not errors and not search_paused:
            from api.services.rental_completion import intake_answer
            answer = intake_answer(tools)
            break
        if route_service_blocked and not rejected_update and not search_paused:
            from api.services.rental_completion import blocked_answer
            goal_blocked_reason = "RENTAL.SELECTED_COMMUTE_UNAVAILABLE"
            answer = blocked_answer(tools, goal_blocked_reason)
            break
        requested_responses = [c.response_request_quote for c in step.calls
                               if isinstance(c, UpdatePreferences) and c.response_request_quote]
        if search_paused and requested_responses and not rejected_update and not errors:
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, 'agent.response_requested_after_save', {
                    'quotes': requested_responses, 'housing_reads_allowed': False,
                    'within_original_call_budget': True})
        if (search_paused and any(isinstance(c,UpdatePreferences) for c in step.calls)
                and not source_consultation_requested(message)
                and not any(isinstance(c, UpdatePreferences) and c.response_request_quote for c in step.calls)
                and all(isinstance(c,UpdatePreferences) or (search_paused and isinstance(c,(SearchHomes,ReadHome,CheckCommute,CompareCommutes))) for c in step.calls)
                and not rejected_update and not errors
                and release.policy.get("conversation_review_mode")=="on_rejection"):
            from api.services.requirement_receipts import (
                has_saved_delta,
                requirement_receipt,
            )
            if has_saved_delta(tools) or tools.notes != {n.id:n for n in context.notes} or paused_this_turn:
                answer = requirement_receipt(tools)
                if tools.notes != {n.id:n for n in context.notes}:
                    answer=answer.model_copy(update={"reply":answer.reply+"补充偏好已记录。"})
                answer=answer.model_copy(update={"reply":answer.reply+"找房仍暂停；需要时可以继续。"})
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session,user_id,run_id,lease_owner)
                    workflows.append_event(run,"agent.requirements_receipt",{"existing_review_policy":True,"no_second_model_needed":True})
                break
        pool = assessment(tools)
        if (compact and release.policy.get("conversation_review_mode") == "on_rejection"
                and pool and any(c.commute in {"measured", "within_reference_goal", "over_reference_goal"} for c in pool.candidates)
                and not rejected_update and not errors
                and answer is None and calls_used < max_calls):
            # The qualified compact release already reserves a final author.
            # Once the bounded factual pool is ready, use that author directly,
            # not another planner pass with the growing transcript and optional
            # detail requests. No extra calls/quotas, no discarded observations.
            answer = AgentStep(action="answer", reply="Compose bounded comparison", intent="preview")
            answer_requires_review = True
            # The read-only final author needs the checked pool, not hundreds
            # of unexamined index rows. Full observations stay authoritative.
            comparison_pool_ids = tuple(UUID(c.listing_id) for c in pool.candidates)
            selection_closure_used = True
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, "agent.pool_ready_for_composition", {
                    "checked_routes": pool.checked_routes, "no_new_tools": True,
                    "existing_compact_repair_policy": True})
            break
        if selection_closure:
            break  # compose once from the chosen candidates' actual observations
    if (answer is None and tools.sources and not rejected_update and calls_used < max_calls
        and not any(e.startswith("LLM.") and e!="LLM.MALFORMED_RESPONSE" for e in errors)):
        # The reserved final author can compose from already accepted observations.
        # It cannot execute the planner's unexecuted tool request or alter needs.
        answer=AgentStep(action="answer",reply="Pending bounded final composition",intent="advise")
        answer_requires_review=True
        with session_factory.begin() as session:
            workflows,run=_owned_run(session,user_id,run_id,lease_owner)
            workflows.append_event(run,"agent.final_composition_recovery",{"no_new_tools":True,"within_original_call_budget":True})
    from api.services.selection_commutes import selected_commute_coverage
    review_status = "not_called"
    # A second model author is not an execution/grounding authority. Explicit
    # release qualification may avoid rewriting an already validated answer;
    # rejected answers still require bounded repair, with all guards unchanged.
    skip_review = (answer is not None and not answer_requires_review and not errors
                   and release.policy.get("conversation_review_mode") == "on_rejection")
    if skip_review:
        review_status = "not_required"
    for review_attempt in range(0 if skip_review else min(2, max_calls - calls_used)):
        if answer is None:
            break
        # Separate expression/grounding pass, never an authority to alter needs.
        # Included in the SAME explicit model-call/time budget, not a hidden agent.
        remaining = (deadline - datetime.now(UTC)).total_seconds()
        if remaining < 1 or token_total >= settings.RENTAL_AGENT_MAX_TOTAL_TOKENS:
            answer = None
            errors.append("AGENT.REVIEW_BUDGET_EXHAUSTED")
        else:
            calls_used += 1
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, "agent.phase", {"stage": "model", "step": calls_used})
            final = None
            try:
                from api.services.conversation_tool_view import model_observations_view
                with timed(phases, "model_review_generate_and_parse", attempt=review_attempt + 1):
                    reviewed = runtime_class(bounded_release).generate_structured(role="rental_intake", prompt_role="rental_answer_review",
                        messages=[{"role": "user", "content": encode({
                            "current_user_message": message,
                            "interaction_contract": interaction,
                            "reference_dialogue_policy": reference_dialogue_policy(tools.state, tools.observations).model_dump(mode="json"),
                            "singapore_datetime": datetime.now(ZoneInfo("Asia/Singapore")).isoformat(),
                            "route_freshness_authority": "Use server freshness_at_read and timezone-aware expires_at; never infer expiry from a UTC calendar date alone.",
                            "recent_dialogue": [] if tools.context_reset else list(context.recent_dialogue[-6:]),
                            "accepted_preferences": model_state_view(tools.state),
                            "rental_dialogue_policy": rental_dialogue_policy(tools.state).model_dump(mode="json"),
                            "selected_candidate_commute_coverage": selected_commute_coverage(answer, tools),
                            "unverified_user_notes": [n.model_dump(mode="json") for n in tools.notes.values()
                                                      if n.status == "unverified"],
                            "candidate_pool_assessment": assessment(tools).model_dump(mode="json") if assessment(tools) else None,
                            "tool_observations_data": model_observations_view(tools.observations, selected_ids=comparison_pool_ids if selection_closure_used else None) if compact else tools.observations,
                            # Compose from evidence, not from the planner's prose:
                            # even a warning-labelled draft anchors invented facts.
                            "answer_plan": answer.model_dump(mode="json", exclude={"action", "calls", "reply", "travel_references", "itinerary_references"}),
                            "response_language": "Chinese" if any('\u3400' <= ch <= '\u9fff' for ch in message) else "English",
                            "draft_validation_errors": errors,
                            "response_schema": grounding_schema(FinalAnswer,sources=tools.sources,listing_ids=tools.observed_listing_ids),
                            "valid_citation_handles": list(tools.sources),
                        })}, *([{"role": "system", "content":
                            "The draft contains a numeric travel statement without grounded attribution. Actual travel measurements need route evidence. A restatement of an accepted user goal is allowed only with travel_references kind=user_goal, exact quoted span text and matching accepted minutes. Otherwise omit unsupported numbers. Do not change preferences."}]
                            if "ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT" in errors else [])],
                        response_model=FinalAnswer, schema_name="rental_agent_answer_review",
                        temperature=0, max_output_tokens=800,
                        timeout_seconds=max(0.1, min(settings.LLM_TIMEOUT_SECONDS, remaining - 0.5)))
                # A rejected completion still consumed provider time/tokens.
                # Account before validating its contents, not only on success.
                usage = reviewed.generation.usage
                token_total += usage.total_tokens or len(json.dumps(tools.observations, ensure_ascii=False))
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.record_model_result(run, model=reviewed.generation.model, fallback_used=False,
                        usage={"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                               "total_tokens": usage.total_tokens})
                final = (reviewed.value if isinstance(reviewed.value, AgentStep) else
                         AgentStep(action="answer", **FinalAnswer.model_validate(reviewed.value).model_dump()))
                if final.action != "answer":
                    raise ValueError("REVIEW_CANNOT_EXECUTE_TOOLS")
                with timed(phases, "answer_validation"):
                    if selection_closure_used and not set(final.listing_ids).issubset(comparison_pool_ids):
                        raise ValueError("ANSWER.REVIEW_CANNOT_REPLACE_MEASURED_SELECTION")
                    final = bind_execution_evidence(final, tools)
                    validate_answer(final, tools)
                final = final.model_copy(update={"listing_ids": final.listing_ids[:3]})
                review_status = "unchanged" if final == answer else "revised"
                answer = final
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.answer_reviewed", {"outcome": review_status})
                break
            except (LLMRuntimeError, ValueError) as exc:
                code = (exc.code.value if isinstance(exc, LLMRuntimeError) else
                        "AGENT.REVIEW_INVALID_SCHEMA" if isinstance(exc, ValidationError) else str(exc))
                errors.append(code)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    if isinstance(exc, LLMRuntimeError) and exc.generation is not None:
                        usage = exc.generation.usage
                        token_total += usage.total_tokens or 0
                        workflows.record_model_result(run, model=exc.generation.model, fallback_used=False,
                            usage={"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                                   "total_tokens": usage.total_tokens})
                    workflows.append_event(run, "agent.review_failed", {"code": code,
                        "issues": list(exc.validation_issues) if isinstance(exc,LLMRuntimeError) else [],
                        "unverified_completion": exc.generation.content if isinstance(exc,LLMRuntimeError) and exc.generation is not None else None,
                        "candidate_answer": final.model_dump(mode="json") if isinstance(final, AgentStep) else None})
                if (isinstance(exc,LLMRuntimeError) and exc.code.value=="LLM.TIMEOUT"
                        and review_attempt==0 and calls_used<max_calls and tools.observations
                        and release.policy.get("conversation_review_mode")=="on_rejection"
                        and token_total+6000<settings.RENTAL_AGENT_MAX_TOTAL_TOKENS
                        and (deadline-datetime.now(UTC)).total_seconds()>=12):
                    # Retry only the read-only final author, once, inside the
                    # original call/token/deadline budget. No tools or edits are
                    # replayed; the failed attempt remains in the audit trace.
                    with session_factory.begin() as session:
                        workflows,run=_owned_run(session,user_id,run_id,lease_owner)
                        workflows.append_event(run,"agent.final_author_retry",{"reason":"transient_timeout","no_new_tools":True,"original_budget":True})
                    continue
                if (isinstance(exc, ValueError) and not isinstance(exc, ValidationError)
                        and review_attempt == 0
                        and calls_used < max_calls):
                    answer = final
                    continue
                answer = None
                review_status = "failed"
    evidence_fallback = False
    if answer is not None:
        from api.services.rental_completion import blocked_answer, completion_gap
        gap = completion_gap(answer, tools)
        if gap:
            goal_blocked_reason = gap
            answer = blocked_answer(tools, gap)
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, "agent.rental_goal_incomplete", {
                    "reason": gap, "displayed_listing_ids": [], "new_calls": False})
    elif any(e.startswith("RENTAL.") for e in errors):
        from api.services.rental_completion import blocked_answer
        goal_blocked_reason = next(e for e in reversed(errors) if e.startswith("RENTAL."))
        answer = blocked_answer(tools, goal_blocked_reason)
    if (answer is None and not rejected_update and not search_paused
            and not tools.state.pending_clarifications and "LLM.TIMEOUT" in errors):
        from api.services.rental_evidence_preview import observed_preview
        try:
            preview = observed_preview(tools, listing_ids=comparison_pool_ids if selection_closure_used else None)
            if preview is not None:
                preview = bind_execution_evidence(preview, tools)
                validate_answer(preview, tools)
                answer, evidence_fallback = preview, True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session,user_id,run_id,lease_owner)
                    workflows.append_event(run,"agent.source_preview",{
                        "policy":"measured_partial_preview_v1","no_new_calls":True,
                        "model_composition_failed":True,"listing_ids":[str(i) for i in answer.listing_ids]})
        except (ValueError, TypeError):
            # No relaxed grounding, stale route or rejected need may escape.
            answer = None
    fallback = answer is None
    if fallback:
        # Persist only independently validated needs; never persist rejected edits
        # or unverified recommendation evidence after final-answer failure.
        from api.services.requirement_receipts import (
            has_saved_delta,
            requirement_receipt,
        )
        needs_saved = has_saved_delta(tools) and not rejected_update and not tools.state.pending_clarifications
        if needs_saved:
            answer = requirement_receipt(tools,incomplete=True)
        else:
            tools = ConversationTools(context, message=message, message_id=message_id, user_id=user_id, task_id=task_id)
            answer = AgentStep(action="answer", reply=(
            "这轮处理没有完成，已有找房条件保持不变，本轮修改尚未保存。请稍后继续，我不会把未查到的房源或路线当成事实。"
            if any('\u3400' <= ch <= '\u9fff' for ch in message) else
            "I could not complete this turn. Your existing requirements are unchanged and this turn's edits were not saved. Unverified homes or routes will not be treated as facts."))
    with session_factory.begin() as session:
        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
        from api.services.selection_commutes import selected_commute_coverage
        answer = answer.model_copy(update={"listing_ids": answer.listing_ids[:3]})
        response = RentalPreferenceService(session).commit(user_id=user_id, task_id=task_id,
            client_message_id=message_id, base_revision=prepared.state.revision,
            message=message, digest=prepared.request_hash, patch=tools.patch,
            proposed_profile=tools.profile, proposed_ready=bool(answer.listing_ids),
            assistant_reply=answer.reply, model=model_name, release_id=release.id,
            fallback_used=fallback or evidence_fallback, extraction_status="unparsed" if fallback else "model",
            workflow_run_id=run_id, agent_managed=True,
            recovered_source_id=tools.recovered_input.source_message_id if tools.recovered_input else None)
        presentation = ("advise" if answer.intent == "update" else "preview" if answer.listing_ids and answer.intent in {"ask", "advise"}
            else "advise" if not answer.listing_ids and answer.intent == "preview" else answer.intent)
        decision = AdvisorDecision(policy_version=AGENT_POLICY_VERSION, action=presentation,
            candidate_ids=tuple(str(i) for i in answer.listing_ids),
            preference_revision=response["preference_revision"], summary=answer.reply,
            model_status="fallback" if fallback or evidence_fallback else "model",
            reason_codes=((goal_blocked_reason,) if goal_blocked_reason else
                ("VALIDATED_PARTIAL_SOURCE_PREVIEW",) if evidence_fallback else ("MODEL_LED_CONSULTATION",)))
        unresolved_source = None
        if fallback and context.pending_input is not None and not has_saved_delta(tools):
            from api.platform.continuation import validate_adoption
            try:
                validate_adoption(context.pending_input,
                    source_id=context.pending_input.source_message_id,
                    confirmation=message.strip(), message=message,
                    revision=prepared.state.revision,
                    values=prepared.state.model_dump(mode="json")["values"], now=datetime.now(UTC))
                unresolved_source = context.pending_input.source_message_id
            except ValueError:
                pass
        additions = {"advisor": decision.model_dump(mode="json"), "conversation_agent": {
            "version": AGENT_POLICY_VERSION, "context_version": context.version,
            "notes": [n.model_dump(mode="json") for n in tools.notes.values()],
            "model_calls": calls_used, "tool_calls": run.tool_calls_used,
            "tool_attempts": tools_used, "total_tokens": token_total,
            "citations": {k: tools.sources[k] for k in answer.citations},
            "errors": errors, "final_answer_valid": not fallback,
            "review_status": review_status,
            "dialogue_intent": answer.intent, "presentation_action": presentation,
            "context_epoch_start_turn": response["turn_sequence"] if tools.context_reset else context.epoch_start_turn,
            "selected_commute_coverage": selected_commute_coverage(answer, tools),
        }}
        if tools.search_result is not None and tools.search_identity == state_identity(tools.state):
            # An empty displayed shortlist still carries the owned search context.
            # Existing commute estimation UI can continue its evidence workflow;
            # do not require an unsupported recommendation just to expose it.
            experience = RecommendationService(session).build_and_store(user_id=user_id,
                task_id=task_id, workflow_run_id=run_id,
                state=PreferenceState.model_validate(response["preference_state"]),
                search_request=tools.search_request, search_result=tools.search_result, advisor=decision, observed_route_ids=tools.route_refs)
            additions.update(recommendation=experience.model_dump(mode="json"),
                             search_result=tools.search_result.model_dump(mode="json"))
        pool_diagnostics = assessment(tools)
        if pool_diagnostics is not None:
            from api.services.candidate_pool import unaddressed_priority_tradeoffs
            workflows.append_event(run, "agent.rental_decision_summary", {
                **pool_diagnostics.model_dump(mode="json"),
                "unaddressed_soft_tradeoff_ids": list(unaddressed_priority_tradeoffs(answer, tools))})
        # Do not pass final prose through legacy extraction/advisor rendering.
        response = RentalPreferenceService(session).add_response_data(workflow_run_id=run_id,
                                                                     additions=additions)
        workflows.append_event(run,"assistance.search_mode",{"paused":search_paused,"source_message_id":message_id})
        if unresolved_source is not None:
            workflows.append_event(run,"input.pending",{"source_message_id":unresolved_source})
        if tools.recovered_input is not None:
            workflows.append_event(run,"input.recovered",{
                "source_message_id":tools.recovered_input.source_message_id,
                "current_message_id":message_id,"original_evidence_preserved":True})
        if answer.route_plans and not fallback:
            workflows.append_event(run, "agent.route_presentation", {
                "policy": "route-comparison-v1",
                "plans": [plan.model_dump(mode="json") for plan in answer.route_plans],
            })
        workflows.append_event(run, "agent.timings", {"phases": phases,
            "elapsed_before_final_commit_ms": round((perf_counter() - started) * 1000, 3),
            "prompt_payload_mode": "compact_schema_v1" if compact else "original"})
        workflows.append_event(run, "agent.committed", {"policy": AGENT_POLICY_VERSION,
            "revision": response["preference_revision"], "model_calls": calls_used,
            "final_answer_valid": not fallback})
        workflows.transition(run, WorkflowPhase.RESPONDING, reason="agent_answer_prepared")
        if fallback:
            run.response_payload = response
            run.resulting_preference_revision = response["preference_revision"]
            workflows.fail_run(run, code="AGENT.CONVERSATION_INCOMPLETE", retryable=True)
        else:
            workflows.complete_run(run, response_payload=response,
                                   resulting_preference_revision=response["preference_revision"])
    return response
