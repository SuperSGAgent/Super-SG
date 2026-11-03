"""Bounded model-led consultation. Network calls never hold a DB write lock."""
from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from time import monotonic, perf_counter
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
from api.domain.conversation_language import (
    chinese_response,
    response_language,
    tools_response_language,
)
from api.domain.journeys import PlanJourney
from api.domain.preferences import (
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
)
from api.domain.rental_advisor import AdvisorDecision, AdvisorQuestion
from api.domain.rental_need_changes import (
    ConversationWireStep,
    LegacyConversationWireStep,
)
from api.domain.workflows import WorkflowConflictError, WorkflowPhase
from api.enrichment.providers import AddressProviderError
from api.llm.contracts import LLMRuntimeError
from api.llm.diagnostics import validation_issues
from api.services.candidate_pool import comparison_delivery_status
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
from api.services.rental_progressive_gate import (
    current_plan,
    presentation_ids,
    source_inspection_ids,
)
from api.services.workflows import RentalWorkflowService


def _owned_run(session, user_id, run_id, lease_owner):
    workflows = RentalWorkflowService(session)
    run = workflows.owned_run(user_id=user_id, run_id=run_id, lock=True)
    if run.status != "running" or run.lease_owner != lease_owner:
        raise WorkflowConflictError("workflow lease changed")
    if run.lease_expires_at is None or run.lease_expires_at <= datetime.now(UTC):
        raise WorkflowConflictError("workflow lease expired")
    return workflows, run



def delivery_rejection_diagnostic(exc, *, stage):
    """Finite internal stage plus registered-format code, never provider prose."""
    code = str(exc).partition(':')[0]
    allowed = {
        'ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT', 'ANSWER.ROUTE_OBSERVATION_EXPIRED',
        'ANSWER.ROUTE_CONTEXT_CHANGED', 'ANSWER.ROUTE_JOURNEY_CHANGED',
        'ANSWER.ROUTE_DURATION_MISMATCH', 'ANSWER.TRAVEL_REFERENCE_NOT_EXACT_SPAN',
        'ANSWER.TRAVEL_REFERENCE_NUMBER_MISMATCH', 'ANSWER.ROUTE_SOURCE_NOT_CITED',
        'ANSWER.SOURCE_QUOTATION_NOT_EXACT_SPAN', 'ANSWER.MONTHLY_PRICE_NOT_SOURCE_GROUNDED',
        'ANSWER.SOURCE_ORIGINAL_NOT_VERBATIM', 'ANSWER.SOURCE_CONSULTATION_NOT_DELIVERED',
        'ANSWER.TOO_MANY_ROUTE_PLANS', 'ANSWER.SOURCE_FACET_DELIVERY_INCOMPLETE',
    }
    if code not in allowed:
        code = 'ANSWER.DELIVERY_VALIDATION_REJECTED'
    return {'stage': stage, 'code': code, 'no_new_calls': True}

def bind_execution_evidence(answer, tools, *, search_paused=False):
    """Backend owns provenance links, not the model's ability to copy source IDs."""
    from api.services.rental_owned_comparison import comparison_scope_clarification
    if getattr(tools, 'message', None) and not getattr(tools, 'task_protocol', False):
        scope_question = comparison_scope_clarification(tools)
        if scope_question is not None:
            # An unresolved owned subset is not a completed comparison or
            # permission to substitute other ads. The ordinary final validator
            # still checks this source-free canonical question on every path.
            return scope_question
    from api.services.rental_response_delivery import is_retained_response
    if is_retained_response(answer, tools):
        return answer
    if not set(answer.citations).issubset(tools.sources):
        raise ValueError("SOURCE_NOT_OBSERVED")
    route_sources = tuple(dict.fromkeys(
        ref.source for ref in (*answer.travel_references, *answer.itinerary_references, *answer.route_plans)
        if ref.source is not None
    ))
    if not set(route_sources).issubset(tools.sources):
        raise ValueError("SOURCE_NOT_OBSERVED")
    # Automatic choices use the shared observed-portfolio objective; explicit
    # user comparisons retain their scope. Render facts from owned typed
    # offer/eligibility/measurement records, not another authoring pass.
    from api.services.rental_advice_delivery import source_advice_projection
    if (not getattr(tools, "task_protocol", False) and not answer.itinerary_references
            and all(p.purpose == "estimate" for p in answer.route_plans)):
        projection = source_advice_projection(tools, listing_ids=answer.listing_ids,
            search_paused=search_paused)
        composed = projection.answer if projection is not None else None
        if composed is not None:
            removed = tuple(key for key in answer.listing_ids if key not in composed.listing_ids)
            if projection.selection_decision is not None:
                selection = projection.selection_decision
                tools.automatic_selection_audit = selection.audit()
                tools.source_advice_omitted_ids = tuple(UUID(key) for key, _ in selection.omissions)
                tools.source_advice_count_omitted_ids = tuple(UUID(key) for key, reason in selection.omissions
                    if reason in {'requested_count_after_objective_comparison', 'farther_evidenced_quality_tradeoff'})
                tools.source_advice_family_omitted_ids = tuple(UUID(key) for key, reason in selection.omissions
                    if reason == 'similar_advertisement_family')
            else:
                from api.domain.rental_selection import bounded_selection_ids
                bounded = bounded_selection_ids(tools.message, answer.listing_ids)
                count_removed = tuple(key for key in answer.listing_ids if key not in bounded)
                tools.source_advice_count_omitted_ids = tuple(dict.fromkeys(
                    (*getattr(tools, "source_advice_count_omitted_ids", ()), *count_removed)))
                removed = tuple(key for key in answer.listing_ids if key not in composed.listing_ids)
                if removed:
                    tools.source_advice_omitted_ids = tuple(dict.fromkeys(
                        (*getattr(tools, "source_advice_omitted_ids", ()), *removed)))
                    tools.source_advice_family_omitted_ids = tuple(dict.fromkeys(
                        (*getattr(tools, "source_advice_family_omitted_ids", ()),
                         *(key for key in removed if key in bounded))))
            if composed.reply != answer.reply or removed:
                tools.source_advice_composed = True
            answer = composed
    from api.services.rental_source_quotation import carry_source_quotations
    from api.services.route_comparison_evidence import (
        bind_equivalent_reference_spans,
        same_reference_measurement,
    )
    answer = carry_source_quotations(answer, bind_equivalent_reference_spans(answer, tools), tools)
    # Aggregate observations unambiguously imply estimate presentation only.
    # Numeric/context/expiry validators still recompute and reject false claims.
    from api.commute.answer_contracts import RoutePlan
    plans = list(answer.route_plans)
    planned = {p.source for p in plans}
    for ref in answer.travel_references:
        if (ref.source and ref.source not in planned
                and not any(same_reference_measurement(tools.observations.get(ref.source, {}),
                    tools.observations.get(source, {})) for source in planned)
                and ref.kind in {"route_mean", "route_median"}
                and ref.metric == "total" and ref.itinerary_index is None
                and tools.observations.get(ref.source, {}).get("route", {}).get("comparison", {}).get("option_count", 0) > 1):
            plans.append(RoutePlan(source=ref.source, purpose="estimate"))
            planned.add(ref.source)
    if len(plans) > 3:
        raise ValueError("ANSWER.TOO_MANY_ROUTE_PLANS")
    answer = carry_source_quotations(answer, answer.model_copy(update={"route_plans": tuple(plans)}), tools)
    # Canonical composition can remove a duplicate family/member and its route.
    # Validate the submitted references above, but cite only the final payload:
    # retained pre-composition route sources would invalidate its exact proof.
    route_sources = tuple(dict.fromkeys(
        ref.source for ref in (*answer.travel_references, *answer.itinerary_references, *answer.route_plans)
        if ref.source is not None
    ))
    selected = set(answer.listing_ids)
    # Cover selected provenance without citing every duplicate child ledger.
    # Eight allowed selected IDs must not imply nine redundant citations when
    # one current search observation already binds the full displayed set.
    cited = (*answer.citations, *route_sources)
    uncovered = selected - set().union(*(tools.source_listing_ids.get(c, set()) for c in cited))
    actual = []
    for source, ids in sorted(tools.source_listing_ids.items(),
            key=lambda item: len(item[1] & selected), reverse=True):
        if ids & uncovered:
            actual.append(source)
            uncovered -= ids
    answer = carry_source_quotations(answer, answer.model_copy(update={"citations": tuple(dict.fromkeys((*answer.citations, *route_sources, *actual)))}), tools)
    from api.services.rental_commute_delivery import deliver_reference_commutes
    return deliver_reference_commutes(answer, tools, search_paused=search_paused)


def validate_answer(answer, tools, *, factual_component=False):
    if factual_component:
        from api.services.rental_presentation import validate_factual_component_scope
        validate_factual_component_scope(answer, tools)
    else:
        component = getattr(tools, '_task_factual_component', None)
        if component is not None:
            # Canonical housing equality cannot launder the appended model prose.
            validate_answer(component, tools, factual_component=True)
    from api.domain.cooking_need import validate_cooking_transition
    validate_cooking_transition(getattr(tools, "original", tools.state), tools.state, getattr(tools, "message", ""))
    from api.services.rental_response_delivery import (
        is_retained_response,
        validate_retained_response,
    )
    if is_retained_response(answer, tools):
        validate_retained_response(answer, tools)
        return
    from api.services.rental_source_facet_delivery import validate_source_facet_delivery
    validate_source_facet_delivery(answer, tools)
    from api.commute.answer_validation import validate_travel_answer
    from api.services.rental_source_quotation import source_quotation_spans
    values = {v.field.value: v.value for v in tools.state.values}
    validate_travel_answer(answer, tools, accepted_goal=values.get("commute.max_minutes"),
                           identity=state_identity(tools.state),
                           source_quote_spans=source_quotation_spans(answer, tools))
    if answer.listing_ids:
        from api.services.rental_task_lifecycle import display_limit, selection_request
        if (selection_request(tools) is not None
                and len(answer.listing_ids) > display_limit(tools)):
            raise ValueError("ANSWER.REQUESTED_SELECTION_COUNT_EXCEEDED")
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
    from api.services.rental_progressive_gate import validate_personalized_selection
    validate_personalized_selection(answer, tools)
    from api.services.rental_price_validation import validate_advertised_monthly_prices
    validate_advertised_monthly_prices(answer, tools, factual_component=factual_component)
    from api.services.rental_constraint_validation import (
        validate_advertised_cooking_limits,
    )
    validate_advertised_cooking_limits(answer, tools)
    from api.services.rental_source_consultation import validate_consultation_delivery
    validate_consultation_delivery(answer, tools)
    from api.services.rental_completion import completion_gap
    gap = completion_gap(answer, tools)
    if gap:
        raise ValueError(gap)
    from api.services.rental_progressive_gate import validate_personalized_delivery
    if not factual_component:
        validate_personalized_delivery(answer, tools)
    if answer.intent == "no_suitable_candidates" and (
        tools.search_result is None or tools.search_identity != state_identity(tools.state)
        or any(r.advisor_group in {"primary", "alternative"} for r in tools.search_result.listings)
    ):
        raise ValueError("NO_RESULTS_REQUIRES_CURRENT_EMPTY_SEARCH")


def run_conversation_turn(*, session_factory, runtime_class, release, prepared,
                          user_id, task_id, message_id, message, run_id, lease_owner,
                          permissions):
    from api.services.conversation_transport import task_context_enabled
    if task_context_enabled(release):
        from api.services.rental_task_lifecycle import run_task_turn
        return run_task_turn(session_factory=session_factory, runtime_class=runtime_class,
            release=release, prepared=prepared, user_id=user_id, task_id=task_id,
            message_id=message_id, message=message, run_id=run_id,
            lease_owner=lease_owner, permissions=permissions)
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
        from api.services.rental_progressive_gate import load_question_history
        progressive_history = load_question_history(session, task_id=task_id,
            epoch=context.epoch_start_turn)
        from api.services.rental_progressive_gate import load_dialogue_answers
        eligibility_answers, bound_eligibility_answer = load_dialogue_answers(session,
            task_id=task_id, epoch=context.epoch_start_turn, message=message)
        # Eligibility evidence uses complete owned reports, not truncated prompt
        # memory or decontextualized unverified notes. This stays backend-only.
        from sqlalchemy import select

        from api.persistence.models import RentalPreferenceTurn
        owned_reports = tuple(session.scalars(select(RentalPreferenceTurn.user_message).where(
            RentalPreferenceTurn.task_id == task_id,
            RentalPreferenceTurn.sequence >= context.epoch_start_turn).order_by(
            RentalPreferenceTurn.sequence)))
        from api.domain.rental_followthrough import rationale_request_goal
        from api.services.rental_response_delivery import (
            load_retained_response_evidence,
        )
        response_goal = rationale_request_goal(message)
        retained_evidence = (load_retained_response_evidence(session, user_id=user_id,
            task_id=task_id, epoch=context.epoch_start_turn) if response_goal else None)
        workflows.append_event(run, "agent.started", {"policy": AGENT_POLICY_VERSION,
            "context_version": context.version, "protocol": "native_tools" if native else "typed_action_json",
            "entry_contract": "unified-task-chat-v1", "model": release.primary.model,
            "membership_authorized": release.primary.membership_authorized,
            "current_user_message": message, "client_message_id": message_id,
            "max_model_calls": settings.RENTAL_AGENT_MAX_MODEL_CALLS})
    tools = ConversationTools(context, message=message, message_id=message_id, user_id=user_id, task_id=task_id, allow_commute=allow_commute)
    tools.run_id = run_id
    tools.progressive_question_history = progressive_history
    tools.retained_response_evidence = retained_evidence
    tools.eligibility_answers = eligibility_answers
    tools.user_reports = (*owned_reports, message)
    tools.language_reports = tools.user_reports
    tools.response_language = response_language(tools.language_reports)
    # Endpoint/release role authorization and configurable prompt roles stay intact.
    # Disable implicit transport fallback so every call remains in this loop's budget.
    bounded_release = replace(release, fallback=None)
    runtime = runtime_class(bounded_release)
    from api.domain.rental_selection import requested_selection_count, selection_limit
    requested_count = requested_selection_count(message)
    selection_contract = {"maximum_displayed_options": selection_limit(message),
        "literal_request": asdict(requested_count) if requested_count else None,
        "instruction": "Keep selected IDs, source prose and cards within this presentation bound. If fewer distinct valid requested choices remain, disclose the partial comparison; do not substitute unrequested options."}
    from api.commute.capabilities import route_capabilities
    from api.domain.requirement_semantics import singapore_today
    messages = [{"role": "system", "content": encode({
        "singapore_date": singapore_today().isoformat(),
        "response_language": tools_response_language(tools),
        "fact_authority": {"advertisements": "reported_not_currently_verified",
                           "numeric_travel": "only_accepted_goal_or_successful_route_with_exact_reference",
                           "route_freshness": "Use server freshness_at_read and timezone-aware expires_at, not date-only comparison. Current routes are usable reference evidence, not proof of doorstep compliance."},
        "interaction_contract": interaction,
        "selection_presentation_contract": selection_contract,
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

    from api.domain.rental_followthrough import (
        existing_source_comparison_requested,
        rental_search_control,
    )
    control = rental_search_control(message)
    search_paused = control == "pause" or (context.search_paused and control != "resume")
    tools.search_paused = search_paused
    tools.source_consultation_refs = context.historical_candidate_refs
    paused_this_turn = control == "pause"
    calls_used = token_total = tools_used = 0
    model_name = release.primary.model
    answer = None
    source_browse_draft_ids = None
    source_consultation_attempted_ids = set()
    source_consultation_terminal = False
    route_failure_terminal = False
    progression_closed = False
    errors = []
    rejected_update = False
    unapplied_housing_update = False
    from api.domain.rental_update_obligation import (
        CurrentUpdateObligation,
        action_targets,
        rejected_targets,
        staged_current_targets,
    )
    update_obligation = CurrentUpdateObligation(source_message_id=message_id)
    validated_update_seen = False
    accepted_response_requested = False
    accepted_response_quotes = []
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
        packet["response_language"] = tools_response_language(tools)
        packet["singapore_datetime"] = datetime.now(ZoneInfo("Asia/Singapore")).isoformat()
        packet["context"]["preferences"] = model_state_view(tools.state)
        packet["context"]["search_paused"] = search_paused
        from api.domain.rental_followthrough import source_consultation_requested
        from api.services.rental_source_consultation import consultation_ids
        requested_source_ids = consultation_ids(tools) if source_consultation_requested(message) else ()
        packet["context"]["paused_source_consultation"] = {
            "allowed": search_paused and bool(requested_source_ids),
            "requested_source_ids": [str(key) for key in requested_source_ids],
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
        packet["comparison_delivery_status"] = comparison_delivery_status(tools).model_dump(mode="json")
        progression = current_plan(tools)
        packet["rental_progressive_plan"] = progression.model_dump(mode="json") if progression else None
        packet["accepted_question_answers"] = [answer.model_dump(mode="json") for answer in tools.eligibility_answers]
        packet["presentable_personal_candidate_ids"] = [str(i) for i in presentation_ids(tools)]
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
                sources=tools.sources, listing_ids=presentation_ids(tools))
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
                            observed_sources=tools.sources,observed_listing_ids=presentation_ids(tools)),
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
            if exc.code.value == "LLM.MALFORMED_RESPONSE":
                update_obligation = update_obligation.reject(rejected_targets(exc.generation))
                unapplied_housing_update = bool(update_obligation.unresolved)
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
        source_consultation_closure = False
        from api.services.rental_owned_comparison import comparison_calls
        from api.services.rental_owned_comparison import (
            comparison_ids as owned_comparison_ids,
        )
        owned_comparison_closure = bool(owned_comparison_ids(tools)) and not rejected_update and not unapplied_housing_update
        if step.action == 'answer' and owned_comparison_closure:
            tools.owned_comparison_completion_attempted = True
            reads = comparison_calls(tools, attempted_ids=source_consultation_attempted_ids,
                tools_remaining=max_tools-tools_used,
                seconds_remaining=(deadline-datetime.now(UTC)).total_seconds())
            if reads:
                step = AgentStep(action='tools', calls=reads)
            else:
                from api.services.rental_owned_comparison import comparison_outcome
                step = comparison_outcome(tools) or step
        from api.services.rental_response_delivery import (
            rationale_needs_current_comparison,
        )
        comparison_read_pending = bool(
            tools.comparison_continuation and tools.search_result is None
            or response_goal and rationale_needs_current_comparison(tools))
        if step.action == 'answer' and comparison_read_pending and not search_paused:
            if tools_used >= max_tools:
                tools.exploration_stop_reason = 'tool_budget_reserved'
            elif (deadline-datetime.now(UTC)).total_seconds() < 20:
                tools.exploration_stop_reason = 'time_budget_reserved_for_answer'
            elif token_total + 6000 >= settings.RENTAL_AGENT_MAX_TOTAL_TOKENS:
                tools.exploration_stop_reason = 'token_budget_reserved_for_answer'
        if (step.action == 'answer' and comparison_read_pending and not search_paused
                and not tools.context_reset and not existing_source_comparison_requested(message)
                and not rejected_update and not unapplied_housing_update and not errors
                and tools_used < max_tools and calls_used < max_calls
                and token_total + 6000 < settings.RENTAL_AGENT_MAX_TOTAL_TOKENS
                and (deadline-datetime.now(UTC)).total_seconds() >= 20):
            from api.services.rental_completion import readiness
            from api.services.rental_progressive_gate import is_source_task
            if readiness(tools).ready and not is_source_task(tools):
                # A preview label cannot discharge an owned comparison act.
                # Reuse the registered search/selection closure and its existing
                # author reserve; no retry, provider or tool allowance is added.
                answer, answer_requires_review = None, True
                step = AgentStep(action='tools', calls=(SearchHomes(tool='listings.search'),))
                selection_closure = True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, ('agent.continued_comparison_followthrough' if tools.comparison_continuation
                        else 'agent.rationale_comparison_followthrough'), {
                        'same_registered_tool_and_original_budget': True,
                        'partial_detail_is_not_full_comparison': bool(tools.search_is_partial),
                        'independent_of_field_delta_and_preview_label': True})
        if (step.action == "answer" and bound_eligibility_answer is not None
                and not search_paused and not rejected_update and tools.search_result is None
                and tools_used < max_tools and calls_used < max_calls
                and (deadline-datetime.now(UTC)).total_seconds() >= 12):
            from api.services.rental_completion import readiness
            if readiness(tools).ready:
                step = AgentStep(action="tools", calls=(SearchHomes(tool="listings.search"),))
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.bound_answer_followthrough", {
                        "topic": bound_eligibility_answer.topic,
                        "same_registered_tool_and_original_budget": True})
        if step.action == 'answer' and not rejected_update:
            from api.services.rental_source_consultation import (
                consultation_calls,
                consultation_scope_clarification,
            )
            clarification = consultation_scope_clarification(tools, search_paused=search_paused)
            if clarification is not None:
                step = clarification
            reads = consultation_calls(tools, attempted_ids=source_consultation_attempted_ids,
                tools_remaining=max_tools-tools_used,
                seconds_remaining=(deadline-datetime.now(UTC)).total_seconds(), search_paused=search_paused)
            if reads:
                answer, answer_requires_review = step, True
                step = AgentStep(action='tools', calls=reads)
                source_consultation_closure = True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.source_consultation_closure', {
                        'listing_ids': [str(call.listing_id) for call in reads],
                        'existing_tool_and_model_budget': True, 'search_remains_paused': True})
        if step.action == "answer" and step.listing_ids:
            from api.services.rental_completion import intake_answer, readiness
            admission = readiness(tools)
            if not admission.ready and not admission.explicit_browsing and not tools.search_is_partial:
                step = intake_answer(tools)
        if step.action == "answer" and calls_used < max_calls and tools_used < max_tools and token_total + 6000 < settings.RENTAL_AGENT_MAX_TOTAL_TOKENS and (deadline - datetime.now(UTC)).total_seconds() >= 15:
            from api.services.rental_progressive_gate import progressive_answer
            material_question = progressive_answer(tools, search_paused=search_paused)
            if material_question is not None:
                step = material_question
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
                    source_browse_draft_ids = step.listing_ids or source_browse_draft_ids
                    step = bind_execution_evidence(step, tools, search_paused=search_paused)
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
        if index == planning_calls - 1 and not (selection_closure or source_consultation_closure or owned_comparison_closure):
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
        tools.search_paused = search_paused
        if owned_comparison_closure:
            tools.owned_comparison_completion_attempted = True
            reads = comparison_calls(tools, attempted_ids=source_consultation_attempted_ids,
                queued_calls=pending_calls, tools_remaining=max_tools-tools_used,
                seconds_remaining=(deadline-datetime.now(UTC)).total_seconds())
            if reads:
                pending_calls.extend(reads)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.owned_comparison_closure', {
                        'listing_ids': [str(read.listing_id) for read in reads],
                        'same_registered_tools_and_original_budget': True,
                        'search_remains_paused': search_paused})
        intake_deferred = False
        for call_index, call in enumerate(pending_calls):
            call_id = tool_call_ids[call_index] if native and not (selection_closure or source_consultation_closure) and call_index < len(tool_call_ids) else None
            from api.services.rental_owned_comparison import (
                comparison_ids as owned_comparison_ids,
            )
            if existing_source_comparison_requested(message) and (
                    not isinstance(call, (UpdatePreferences, ReadHome))
                    or isinstance(call, ReadHome) and call.listing_id not in owned_comparison_ids(tools)):
                observation({'tool_skipped': 'RENTAL.OWNED_COMPARISON_SCOPE_ONLY',
                    'instruction': 'Only reread the explicitly requested previously displayed source IDs; no new search, unshown ID, route call or cached route lookup is authorized.'}, call_id)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.owned_comparison_scope_enforced', {
                        'tool': call.tool, 'tool_executed': False,
                        'allowed_listing_ids': [str(key) for key in owned_comparison_ids(tools)]})
                continue
            if (owned_comparison_closure and isinstance(call, ReadHome)
                    and call.listing_id in source_consultation_attempted_ids):
                observation({'tool_skipped': 'SOURCE.ALREADY_ATTEMPTED_THIS_TURN',
                    'listing_id': str(call.listing_id),
                    'instruction': 'Do not reread or retry the same requested source in this bounded comparison.'}, call_id)
                continue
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
                if search_paused and isinstance(call, ReadHome) and source_consultation_requested(message):
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.tool_skipped", {
                            "tool": call.tool, "listing_id": str(call.listing_id),
                            "code": "AGENT.TOOL_BUDGET_EXHAUSTED", "tool_executed": False})
                continue
            if search_paused and isinstance(call, ReadHome) and source_consultation_requested(message):
                from api.services.rental_source_consultation import consultation_ids
                if call.listing_id not in consultation_ids(tools):
                    observation({'tool_skipped': 'SOURCE.OUTSIDE_REQUESTED_DISPLAYED_SCOPE',
                        'instruction': 'Read only the specifically requested owned displayed source; clarify an ambiguous reference, never expand to other ads.'}, call_id)
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.tool_skipped", {
                            "tool": call.tool, "listing_id": str(call.listing_id),
                            "code": "SOURCE.OUTSIDE_REQUESTED_DISPLAYED_SCOPE", "tool_executed": False})
                    continue
            from api.services.rental_progressive_gate import is_source_task
            if ((rejected_update or unapplied_housing_update)
                    and (isinstance(call, (SearchHomes, CheckCommute, CompareCommutes))
                        or isinstance(call, ReadHome) and (not is_source_task(tools)
                            or bool(owned_comparison_ids(tools))))):
                code = "PREFERENCES.REJECTED_UPDATE_BLOCKS_DEPENDENT_SEARCH"
                errors.append(code)
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.tool_skipped", {"tool": call.tool, "code": code})
                observation({"tool_error": code, "instruction":
                    "Correct the rejected requirement update before searching. Independent explicitly scoped source inspection or factual place questions may still be answered; the dependent comparison is incomplete."}, call_id)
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
            try:
                parameters = tools.parameters(call)
            except ValueError as exc:
                if isinstance(call, UpdatePreferences):
                    rejected_update = True
                    update_obligation = update_obligation.reject(action_targets(call.model_dump(mode='json')))
                    unapplied_housing_update = bool(update_obligation.unresolved)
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
            if isinstance(call, ReadHome):
                source_consultation_attempted_ids.add(call.listing_id)
            route_state_before = (dict(tools.route_refs), tools.search_result,
                                  tools.search_request, tools.search_identity,
                                  set(tools.observed_listing_ids), tools.search_is_partial)
            try:
                # Read-only DB session, no row locks. Provider calls use fixed endpoint.
                with timed(phases, "tool_database_and_provider", tool=name), session_factory() as session:
                    if isinstance(call, CompareCommutes):
                        # Leave the existing final-author reserve intact. A short
                        # batch returns explicit unchecked IDs, not extra time.
                        sampled_mono, sampled_wall = monotonic(), datetime.now(UTC)
                        tools.comparison_seconds_budget = max(0, min(15,
                            (deadline - sampled_wall).total_seconds() - 12,
                            tool.timeout_ms / 1000 - (sampled_wall - tool.started_at).total_seconds()))
                        tools.comparison_deadline = sampled_mono + tools.comparison_seconds_budget
                        def comparison_control():
                            from api.persistence.models import RentalWorkflowRun
                            with session_factory() as control_session:
                                from api.services.comparison_deadline import (
                                    bound_session,
                                )
                                bound_session(control_session)
                                current = control_session.get(RentalWorkflowRun, run_id, populate_existing=True)
                                return bool(current and current.status == "running" and current.lease_owner == lease_owner
                                    and current.lease_expires_at and current.lease_expires_at > datetime.now(UTC))
                        tools.comparison_control = comparison_control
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
                        "Keep search paused for source-only consultation; report this actual failed read without new discovery. "
                        "Otherwise revalidate current source within the remaining budget. Do not erase historical advertisement claims; "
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
                if isinstance(call, CompareCommutes):
                    # Record coverage before any normal/recovery terminal branch
                    # can compose from this tool's evidence or failure.
                    from api.services.candidate_pool import record_comparison_coverage
                    record_comparison_coverage(tools, call, result)
                if isinstance(call, UpdatePreferences):
                    if result.get("status") == "staged_not_committed":
                        response_purpose = result.get("response_request", {})
                        if response_purpose.get("status") == "accepted":
                            accepted_response_requested = True
                            if response_purpose["quote"] not in accepted_response_quotes:
                                accepted_response_quotes.append(response_purpose["quote"])
                        elif response_purpose.get("status") == "rejected":
                            workflows.append_event(run, "agent.response_purpose_rejected", {
                                "code": response_purpose["code"],
                                "source_message_id": message_id,
                                "independently_validated_delta_retained": True,
                                "response_requested": False, "permission_granted": False})
                    if result.get("status") == "staged_not_committed":
                        update_obligation = update_obligation.accept(
                            staged_current_targets(call, tools, message_id), source_message_id=message_id)
                        validated_update_seen = True
                        unapplied_housing_update = bool(update_obligation.unresolved)
                    elif result.get("status") == "failed":
                        update_obligation = update_obligation.reject(action_targets(call.model_dump(mode='json')))
                        unapplied_housing_update = bool(update_obligation.unresolved)
                if result["status"] == "failed":
                    workflows.fail_sync_tool(run, tool, code=result["code"])
                else:
                    for child_index, child in enumerate(result.get("route_observations", [])):
                        child["source_id"] = f"{source_id}-route-{child_index + 1}"
                        tools.observations[child["source_id"]] = {"tool": "commute.check", **child}
                    if isinstance(call, CompareCommutes):
                        # This is a derived post-measurement plan, not the
                        # pre-registration snapshot produced inside the tool.
                        measured_plan = current_plan(tools)
                        result["rental_progressive_plan"] = measured_plan.model_dump(mode="json") if measured_plan else None
                        workflows.append_event(run, "agent.post_measurement_projection", {
                            "after_child_observations_registered": True,
                            "measurement_facts_unchanged": True,
                            "plan": result["rental_progressive_plan"]})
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
            if isinstance(call, ReadHome):
                result.setdefault('listing_id', str(call.listing_id))
            model_result = model_tool_view(result) if compact else result
            observation({"tool_result_data": {"source_id": source_id, "tool": name, **model_result}}, call_id)
            tools.observations[source_id] = {"tool": name, **result}
            if (isinstance(call, ReadHome) and result.get("status") == "succeeded"
                    and search_paused and not rejected_update
                    and call_index == len(pending_calls) - 1):
                from api.services.rental_source_consultation import consultation_calls
                remaining_reads = consultation_calls(tools,
                    attempted_ids=source_consultation_attempted_ids,
                    tools_remaining=max_tools-tools_used,
                    seconds_remaining=(deadline-datetime.now(UTC)).total_seconds(),
                    search_paused=search_paused)
                if remaining_reads:
                    pending_calls.extend(remaining_reads)
                    source_consultation_closure = True
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, 'agent.source_consultation_closure', {
                            'listing_ids': [str(read.listing_id) for read in remaining_reads],
                            'existing_tool_and_model_budget': True, 'search_remains_paused': True})
            if isinstance(call, SearchHomes) and result.get("status") == "succeeded" and not rejected_update:
                from api.services.rental_progressive_gate import progressive_answer
                material_answer = progressive_answer(tools, search_paused=search_paused)
                if material_answer is not None and not any(isinstance(c, UpdatePreferences)
                        for c in pending_calls[call_index + 1:]):
                    answer, answer_requires_review, progression_closed = material_answer, False, True
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.progressive_narrowing", {
                            "plan": current_plan(tools).model_dump(mode="json"),
                            "no_new_model_or_provider_calls": True,
                            "matching_completed": False})
                    break
            if (isinstance(call, ReadHome) and result.get("status") == "failed"
                    and not source_consultation_closure and not owned_comparison_closure):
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
                tools.eligibility_answers = ()
            if (isinstance(call, UpdatePreferences) and result.get("status") == "staged_not_committed"
                    and len(step.calls)==1
                    and context.recent_dialogue and not search_paused and not errors
                    and not existing_source_comparison_requested(message)
                    and rental_dialogue_policy(tools.state).automatic_comparison_ready
                    and (readiness(tools).ready or readiness(tools).explicit_browsing)
                    and tools_used < max_tools and calls_used < max_calls
                    and (deadline-datetime.now(UTC)).total_seconds()>=12):
                pending_calls.append(SearchHomes(tool="listings.search"))
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session,user_id,run_id,lease_owner)
                    workflows.append_event(run,"agent.followthrough_search",{"reason":"clarification_updates_existing_housing_task","same_registered_tools_and_budget":True})
            if (isinstance(call, SearchHomes) and result.get("status") == "succeeded"
                    and not tools.search_is_partial and not is_source_task(tools)
                    and not existing_source_comparison_requested(message)):
                tools.automatic_choice_scope = True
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
                from api.services.rental_response_delivery import (
                    rationale_comparison_call,
                )
                pool_call = rationale_comparison_call(tools, pool_call)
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
            if isinstance(call, CompareCommutes) and not rejected_update and not search_paused:
                from api.services.rental_completion import (
                    controlled_route_failure,
                    controlled_scoped_gap,
                )
                try:
                    controlled = (controlled_route_failure(tools)
                        if call_index == len(pending_calls) - 1 else None)
                    if controlled is None and call_index == len(pending_calls) - 1 and (
                            max_tools - tools_used < 2
                            or (deadline - datetime.now(UTC)).total_seconds() < 20
                            or settings.RENTAL_AGENT_MAX_TOTAL_TOKENS - token_total <= 9000):
                        controlled = controlled_scoped_gap(tools)
                    if controlled is not None:
                        candidate, failure_kind = controlled
                        candidate = bind_execution_evidence(candidate, tools)
                        validate_answer(candidate, tools)
                        answer, answer_requires_review = candidate, False
                        goal_blocked_reason = ("RENTAL.SCOPED_COMPARISON_INCOMPLETE" if failure_kind == "scoped_hard_constraint_gap"
                            else "RENTAL.DESTINATION_UNRESOLVED" if failure_kind == "destination_unresolved"
                            else "RENTAL.SELECTED_COMMUTE_UNAVAILABLE")
                        route_failure_terminal = True
                        with session_factory.begin() as session:
                            workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                            workflows.append_event(run, "agent.rental_scope_gap_completed" if failure_kind == "scoped_hard_constraint_gap" else "agent.route_failure_completed", {
                                "reason": failure_kind, "matching_completed": False,
                                "ordinary_answer_validation_passed": True,
                                "no_new_model_or_provider_calls": True})
                        break
                except (ValueError, TypeError):
                    pass  # A failed normal guard is not a terminal-completion waiver.
            if isinstance(call, CompareCommutes) and result.get("blocked_reason"):
                route_service_blocked = True
            if (isinstance(call, CompareCommutes) and result.get("status") == "succeeded"
                    and not result.get("blocked_reason")):
                # A successful route is not a completed housing comparison.
                # At most one extra discovery batch uses the ORIGINAL budget;
                # retain the final author reserve and never replay attempted IDs.
                from api.services.candidate_pool import (
                    assess_execution,
                    continuation_call,
                )
                gate = assess_execution(tools, extended=tools.exploration_extended,
                    tools_remaining=max_tools - tools_used,
                    seconds_remaining=(deadline - datetime.now(UTC)).total_seconds(),
                    tokens_remaining=settings.RENTAL_AGENT_MAX_TOTAL_TOKENS - token_total,
                    final_author_available=calls_used < max_calls,
                    control_allows_work=not (search_paused or rejected_update or errors)
                        and call_index == len(pending_calls) - 1)
                if gate.action == "advance":
                    # Complete the already authorized list before buying a new
                    # search+route pair. Both use only the original allowance.
                    continued_call = continuation_call(tools)
                    if continued_call is None:
                        tools.exploration_extended = True  # New discovery only.
                    pending_calls.append(continued_call or SearchHomes(tool="listings.search",
                        offset=min(12, len(tools.search_result.listings))))
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, "agent.rental_exploration_advanced", {
                            "reason": gate.reason,
                            "purpose": "unfinished_authorized_worklist" if continued_call else "new_bounded_discovery",
                            "original_budget_only": True})
            elif isinstance(call, CompareCommutes):
                tools.exploration_stop_reason = result.get("blocked_reason") or result.get("code") or "route_evidence_unavailable"
        if not rejected_update and not unapplied_housing_update:
            from api.services.rental_owned_comparison import comparison_outcome
            compared = comparison_outcome(tools)
            if compared is not None:
                try:
                    compared = bind_execution_evidence(compared, tools, search_paused=search_paused)
                    validate_answer(compared, tools)
                except (ValueError, TypeError):
                    pass
                else:
                    answer, answer_requires_review = compared, False
                    source_consultation_terminal = True
                    from api.services.rental_source_consultation import _read_sources
                    read_ids = tuple(row.listing_id for row, _ in _read_sources(tools,
                        listing_ids=owned_comparison_ids(tools)))
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, 'agent.owned_source_comparison_completed', {
                            'listing_ids': [str(key) for key in owned_comparison_ids(tools)],
                            'matching_completed': False, 'recommendation_cards': False,
                            'current_owned_detail_receipts': bool(read_ids),
                            'read_listing_ids': [str(key) for key in read_ids],
                            'requested_comparison_complete': read_ids == owned_comparison_ids(tools),
                            'search_remains_paused': search_paused,
                            'historical_numeric_routes_reused': False,
                            'ordinary_answer_validation_passed': True})
                    break
        if search_paused and source_consultation_attempted_ids and not rejected_update:
            from api.services.rental_source_consultation import (
                source_consultation_quote,
            )
            quoted = source_consultation_quote(tools, search_paused=search_paused)
            if quoted is not None:
                try:
                    quoted = bind_execution_evidence(quoted, tools, search_paused=search_paused)
                    validate_answer(quoted, tools)
                except (ValueError, TypeError):
                    pass  # No softened validation; existing recovery remains.
                else:
                    answer, answer_requires_review = quoted, False
                    source_consultation_terminal = True
                    with session_factory.begin() as session:
                        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                        workflows.append_event(run, 'agent.source_consultation_completed', {
                            'listing_ids': [str(key) for key in quoted.listing_ids],
                            'typed_current_detail_receipts': True,
                            'ordinary_answer_validation_passed': True,
                            'no_new_model_calls': True, 'matching_completed': False,
                            'search_remains_paused': True})
                    break
        if progression_closed or route_failure_terminal:
            break
        if intake_deferred and not rejected_update and not errors and not search_paused:
            from api.services.rental_completion import intake_answer
            answer = intake_answer(tools)
            break
        if route_service_blocked and not rejected_update and not search_paused:
            from api.services.rental_completion import blocked_answer
            goal_blocked_reason = "RENTAL.SELECTED_COMMUTE_UNAVAILABLE"
            answer = blocked_answer(tools, goal_blocked_reason)
            break
        requested_responses = accepted_response_quotes
        if search_paused and requested_responses and not rejected_update and not errors:
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, 'agent.response_requested_after_save', {
                    'quotes': requested_responses, 'housing_reads_allowed': False,
                    'within_original_call_budget': True})
        if (search_paused and any(isinstance(c,UpdatePreferences) for c in step.calls)
                and not source_consultation_requested(message)
                and not accepted_response_requested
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
            # Composition is not a sufficiency assertion. Use the same typed
            # status as normal/recovery delivery, including useful partial work.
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
                    "comparison_delivery_status": comparison_delivery_status(tools).model_dump(mode="json"),
                    "existing_compact_repair_policy": True})
            break
        if source_consultation_closure and calls_used >= max_calls:
            answer = None  # No extra author call; use verified source quotes.
        if selection_closure or source_consultation_closure:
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
    if assessment(tools) is not None and not hasattr(tools, "comparison_execution_allowance"):
        # Early answers and recovery share the same allowance/status contract;
        # this snapshot grants no execution and adds no delivery prose itself.
        from api.services.candidate_pool import assess_execution
        assess_execution(tools, extended=tools.exploration_extended,
            tools_remaining=max_tools - tools_used,
            seconds_remaining=(deadline - datetime.now(UTC)).total_seconds(),
            tokens_remaining=settings.RENTAL_AGENT_MAX_TOTAL_TOKENS - token_total,
            final_author_available=calls_used < max_calls,
            control_allows_work=not (search_paused or rejected_update or errors))
    review_status = "not_called"
    # A second model author is not an execution/grounding authority. Explicit
    # release qualification may avoid rewriting an already validated answer;
    # rejected answers still require bounded repair, with all guards unchanged.
    skip_review = source_consultation_terminal or route_failure_terminal or (
        answer is not None and not answer_requires_review and not errors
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
                            "selection_presentation_contract": selection_contract,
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
                            "comparison_delivery_status": comparison_delivery_status(tools).model_dump(mode="json"),
                            "rental_progressive_plan": current_plan(tools).model_dump(mode="json") if current_plan(tools) else None,
                            "accepted_question_answers": [a.model_dump(mode="json") for a in tools.eligibility_answers],
                            "tool_observations_data": model_observations_view(tools.observations, selected_ids=comparison_pool_ids if selection_closure_used else None) if compact else tools.observations,
                            # Compose from evidence, not from the planner's prose:
                            # even a warning-labelled draft anchors invented facts.
                            "answer_plan": answer.model_dump(mode="json", exclude={"action", "calls", "reply", "travel_references", "itinerary_references"}),
                            "response_language": tools_response_language(tools),
                            "draft_validation_errors": errors,
                            "response_schema": grounding_schema(FinalAnswer,sources=tools.sources,listing_ids=presentation_ids(tools)),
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
                source_browse_draft_ids = final.listing_ids or source_browse_draft_ids
                if final.action != "answer":
                    raise ValueError("REVIEW_CANNOT_EXECUTE_TOOLS")
                with timed(phases, "answer_validation"):
                    if selection_closure_used and not set(final.listing_ids).issubset(comparison_pool_ids):
                        raise ValueError("ANSWER.REVIEW_CANNOT_REPLACE_MEASURED_SELECTION")
                    from api.services.rental_progressive_gate import progressive_answer
                    final = progressive_answer(tools, search_paused=search_paused) or final
                    final = bind_execution_evidence(final, tools, search_paused=search_paused)
                    validate_answer(final, tools)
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
    from api.services.rental_source_consultation import consultation_failure_answer
    failed_consultation = consultation_failure_answer(tools)
    if failed_consultation is not None:
        answer = failed_consultation
        goal_blocked_reason = 'SOURCE.CONSULTATION_READ_FAILED'
    evidence_fallback = False
    delivery_rejections = []
    source_browse_fallback = False
    source_consultation_fallback = False
    if answer is None and not rejected_update and not unapplied_housing_update:
        from api.services.rental_owned_comparison import comparison_scope_clarification
        scope_question = comparison_scope_clarification(tools)
        if scope_question is not None:
            try:
                scope_question = bind_execution_evidence(scope_question, tools, search_paused=search_paused)
                validate_answer(scope_question, tools)
            except (ValueError, TypeError) as exc:
                delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_1"))
            else:
                answer, evidence_fallback = scope_question, True
                goal_blocked_reason = 'SOURCE.COMPARISON_SCOPE_UNRESOLVED'
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.owned_source_scope_clarified', {
                        'ordinary_answer_validation_passed': True,
                        'after_author_failure': bool(errors), 'no_new_calls': True,
                        'source_scope_resolved': False, 'source_read_completed': False,
                        'matching_completed': False})
    if not rejected_update and not route_failure_terminal:
        from api.services.rental_progressive_gate import progressive_answer
        progression_answer = progressive_answer(tools, search_paused=search_paused)
        if progression_answer is not None:
            answer = progression_answer
    if response_goal and not rejected_update and not unapplied_housing_update:
        from api.services.rental_response_delivery import (
            current_rationale_answer,
            is_retained_response,
            retained_response_answer,
        )
        explained = current_rationale_answer(tools)
        if explained is None:
            explained = retained_response_answer(tools)
        if explained is not None:
            try:
                explained = bind_execution_evidence(explained, tools, search_paused=search_paused)
                validate_answer(explained, tools)
            except (ValueError, TypeError) as exc:
                delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_2"))
            else:
                answer = explained
                if is_retained_response(explained, tools):
                    tools.sources.update(retained_evidence.view.sources)
                else:
                    tools.source_advice_composed = True
    continuation_preview_incomplete = bool(tools.comparison_continuation
        and answer is not None and not answer.listing_ids and comparison_pool_ids)
    if (answer is None or continuation_preview_incomplete) and not rejected_update and not search_paused:
        from api.services.rental_advice_delivery import source_bound_advice_subset
        scoped_ids = tuple(source_browse_draft_ids or ())
        if not scoped_ids and tools.search_result is not None:
            scoped_ids = tuple(row.listing_id for row in tools.search_result.listings
                if row.listing_id in comparison_pool_ids)
        try:
            composed, omitted = source_bound_advice_subset(tools, listing_ids=scoped_ids)
            if composed is not None:
                composed = bind_execution_evidence(composed, tools)
                validate_answer(composed, tools)
                answer, evidence_fallback = composed, True
                tools.source_advice_omitted_ids = omitted
                goal_blocked_reason = None
                tools.source_advice_composed = True
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_3"))
    if (tools.comparison_continuation and answer is not None and not answer.listing_ids
            and not rejected_update and not unapplied_housing_update and not search_paused):
        from api.services.rental_completion import continued_comparison_partial
        try:
            partial = continued_comparison_partial(tools)
            partial = bind_execution_evidence(partial, tools)
            validate_answer(partial, tools)
            answer = partial
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_4"))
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
    if answer is None and not rejected_update and not search_paused:
        from api.services.rental_completion import (
            controlled_route_failure,
            controlled_scoped_gap,
        )
        try:
            controlled = controlled_route_failure(tools) or controlled_scoped_gap(tools)
            if controlled is not None:
                candidate, failure_kind = controlled
                candidate = bind_execution_evidence(candidate, tools)
                validate_answer(candidate, tools)
                answer = candidate
                goal_blocked_reason = ("RENTAL.SCOPED_COMPARISON_INCOMPLETE" if failure_kind == "scoped_hard_constraint_gap"
                    else "RENTAL.DESTINATION_UNRESOLVED" if failure_kind == "destination_unresolved"
                    else "RENTAL.SELECTED_COMMUTE_UNAVAILABLE")
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, "agent.rental_scope_gap_completed" if failure_kind == "scoped_hard_constraint_gap" else "agent.route_failure_completed", {
                        "reason": failure_kind, "matching_completed": False,
                        "ordinary_answer_validation_passed": True,
                        "no_new_model_or_provider_calls": True,
                        "after_author_rejection": True})
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_5"))
    if answer is None and any(e.startswith("RENTAL.") for e in errors):
        from api.services.rental_completion import blocked_answer
        goal_blocked_reason = next(e for e in reversed(errors) if e.startswith("RENTAL."))
        answer = blocked_answer(tools, goal_blocked_reason)
    if answer is None and not rejected_update:
        from api.services.rental_source_consultation import source_consultation_quote
        try:
            preview = source_consultation_quote(tools, search_paused=search_paused)
            if preview is not None:
                preview = bind_execution_evidence(preview, tools, search_paused=search_paused)
                validate_answer(preview, tools)
                answer, evidence_fallback, source_consultation_fallback = preview, True, True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.source_preview', {
                        'policy': 'owned_displayed_detail_quote_v1', 'no_new_calls': True,
                        'listing_ids': [str(i) for i in answer.listing_ids], 'search_remains_paused': True})
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_6"))
            answer = None
    if answer is None and not rejected_update and not search_paused:
        from api.services.rental_source_browse import source_browse
        try:
            preview = source_browse(tools, listing_ids=source_browse_draft_ids, search_paused=search_paused)
            if preview is not None:
                preview = bind_execution_evidence(preview, tools, search_paused=search_paused)
                validate_answer(preview, tools)
                answer, evidence_fallback, source_browse_fallback = preview, True, True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                    workflows.append_event(run, 'agent.source_preview', {
                        'policy': 'verbatim_ad_browse_v1', 'no_new_calls': True,
                        'model_composition_failed': True, 'listing_ids': [str(i) for i in answer.listing_ids]})
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_7"))
            answer = None
    if (answer is None and not rejected_update and not search_paused
            and not tools.state.pending_clarifications and "LLM.TIMEOUT" in errors):
        from api.services.rental_evidence_preview import observed_preview
        try:
            from api.domain.rental_selection import bounded_selection_ids
            preview_ids = (tuple(row.listing_id for row in tools.search_result.listings
                if row.listing_id in comparison_pool_ids) if selection_closure_used and tools.search_result else
                tuple(row.listing_id for row in tools.search_result.listings) if tools.search_result else ())
            preview = observed_preview(tools, listing_ids=bounded_selection_ids(message, preview_ids))
            if preview is not None:
                preview = bind_execution_evidence(preview, tools, search_paused=search_paused)
                validate_answer(preview, tools)
                answer, evidence_fallback = preview, True
                with session_factory.begin() as session:
                    workflows, run = _owned_run(session,user_id,run_id,lease_owner)
                    workflows.append_event(run,"agent.source_preview",{
                        "policy":"measured_partial_preview_v1","no_new_calls":True,
                        "model_composition_failed":True,"listing_ids":[str(i) for i in answer.listing_ids]})
        except (ValueError, TypeError) as exc:
            delivery_rejections.append(delivery_rejection_diagnostic(exc, stage="recovery_8"))
            # No relaxed grounding, stale route or rejected need may escape.
            answer = None
    from api.services.rental_independent_facts import response_only_scope
    from api.services.requirement_receipts import has_saved_delta
    factual_place_only = response_only_scope(tools) and not has_saved_delta(tools)
    if unapplied_housing_update and not factual_place_only:
        from api.services.rental_progressive_gate import is_source_task
        useful_current_source = bool(answer is not None and answer.listing_ids
            and getattr(tools, "source_advice_composed", False))
        if not ((is_source_task(tools) and not existing_source_comparison_requested(message)) or useful_current_source):
            answer = None
            goal_blocked_reason = "RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED"
            errors.append(goal_blocked_reason)
            with session_factory.begin() as session:
                workflows, run = _owned_run(session, user_id, run_id, lease_owner)
                workflows.append_event(run, "agent.requirement_update_unapplied", {
                    "matching_completed": False, "this_input_applied": False,
                    "source_message_id": message_id, "no_rejected_values_adopted": True})
    fallback = answer is None
    if fallback:
        # Persist only independently validated needs; never persist rejected edits
        # or unverified recommendation evidence after final-answer failure.
        from api.services.requirement_receipts import (
            has_saved_delta,
            requirement_receipt,
        )
        needs_saved = has_saved_delta(tools) and not tools.state.pending_clarifications
        if needs_saved:
            answer = requirement_receipt(tools,incomplete=True)
            if unapplied_housing_update:
                answer = answer.model_copy(update={"reply": answer.reply + (
                    "本轮另有修改尚未应用；这里只保留了已通过验证的条件。"
                    if chinese_response(tools) else
                    " Other proposed changes were not applied; only independently validated requirements were saved.")})
        elif bound_eligibility_answer is not None and not tools.context_reset:
            answer = AgentStep(action="answer", intent="advise", reply=(
                "入住信息已记下，但这次还没完成房源比较；不会把不符合条件的房源当作推荐。"
                if chinese_response(tools) else
                "Your occupancy answer is recorded, but this comparison is incomplete. I will not recommend incompatible homes."))
        else:
            # Recovery discards unvalidated tool/preference mutations, not the
            # independently loaded/reduced owned question-answer authority.
            # In particular, current role changes may intentionally reduce it
            # to empty; never restore an earlier occupant's answer instead.
            accepted_eligibility_answers = tools.eligibility_answers
            if not update_obligation.unresolved:
                tools = ConversationTools(context, message=message, message_id=message_id, user_id=user_id, task_id=task_id)
            tools.language_reports = (*owned_reports, message)
            tools.response_language = response_language(tools.language_reports)
            tools.eligibility_answers = accepted_eligibility_answers
            answer = AgentStep(action="answer", reply=(
            "这轮处理没有完成，已有找房条件保持不变，本轮修改尚未保存。请稍后继续，我不会把未查到的房源或路线当成事实。"
            if chinese_response(tools) else
            "I could not complete this turn. Your existing requirements are unchanged and this turn's edits were not saved. Unverified homes or routes will not be treated as facts."))
    from api.services.rental_progressive_gate import is_source_task
    from api.services.rental_update_closure import unresolved_update_receipt
    from api.services.requirement_receipts import requirement_receipt
    if update_obligation.unresolved:
        answer = requirement_receipt(tools) if factual_place_only else unresolved_update_receipt(tools, update_obligation)
        tools.unresolved_update_receipt = answer
        from api.services.rental_independent_facts import independent_factual_answer
        from api.services.rental_source_consultation import source_consultation_quote
        source_facts = source_consultation_quote(tools, search_paused=search_paused)
        other_facts = independent_factual_answer(tools) if source_facts is None else None
        if source_facts is not None:
            answer = source_facts
        elif other_facts is not None:
            prefix = other_facts.reply + '\n'
            refs = tuple(ref.model_copy(update={'reply_start': ref.reply_start + len(prefix),
                'reply_end': ref.reply_end + len(prefix)}) for ref in answer.travel_references)
            answer = answer.model_copy(update={'reply': prefix + answer.reply,
                'citations': other_facts.citations, 'travel_references': refs})
        answer = bind_execution_evidence(answer, tools, search_paused=search_paused)
        validate_answer(answer, tools)
        fallback = not (source_facts is not None or other_facts is not None)
        goal_blocked_reason = "RENTAL.REQUIREMENT_UPDATE_NOT_APPLIED"
    elif (search_paused and validated_update_seen and not accepted_response_requested
            and not is_source_task(tools) and not existing_source_comparison_requested(message)):
        answer = requirement_receipt(tools)
        answer = answer.model_copy(update={'reply': answer.reply + (
            '找房仍暂停；需要时可以继续。' if chinese_response(tools)
            else ' Search remains paused; you can resume when needed.')})
        answer = bind_execution_evidence(answer, tools, search_paused=search_paused)
        validate_answer(answer, tools)
    from api.services.rental_completion import complete_intake_answer, readiness
    completed_intake = None
    try:
        completed_intake = complete_intake_answer(tools,
            incomplete=fallback,
            response_requested=accepted_response_requested, rejected_update=rejected_update,
            unapplied_update=unapplied_housing_update)
        if completed_intake is not None:
            completed_intake = bind_execution_evidence(completed_intake, tools, search_paused=search_paused)
            validate_answer(completed_intake, tools)
    except (ValueError, TypeError) as exc:
        # Optional communication projection cannot roll back independently valid
        # needs or replace the prior answer with unchecked new text. Business,
        # source and ordinary author validation remain outside this boundary.
        completed_intake = None
        with session_factory.begin() as session:
            workflows, run = _owned_run(session, user_id, run_id, lease_owner)
            code = str(exc)
            workflows.append_event(run, "agent.intake_progress_projection_failed", {
                "exception_type": type(exc).__name__,
                "validation_code": code if code.startswith(("ANSWER.", "RENTAL.", "SOURCE_")) else None,
                "prior_answer_retained": True, "unchecked_projection_delivered": False,
                "no_new_model_or_provider_calls": True})
    if completed_intake is not None:
        # Final projection, including normal review and receipt recovery. This
        # neither short-circuits the release's author/review policy nor adds calls.
        answer = completed_intake
        with session_factory.begin() as session:
            workflows, run = _owned_run(session, user_id, run_id, lease_owner)
            workflows.append_event(run, "agent.intake_progress_completed", {
                "missing_fields": [field.value for field in readiness(tools).missing_fields],
                "accepted_delta_only": True, "source_free": True,
                "no_new_model_or_provider_calls": True})
    with session_factory.begin() as session:
        workflows, run = _owned_run(session, user_id, run_id, lease_owner)
        from api.services.selection_commutes import selected_commute_coverage
        # Diagnostic records share the existing durable commit acquisition and
        # transaction. Rejected drafts add no DB checkout, wait or deadline.
        for diagnostic in delivery_rejections[:8]:
            workflows.append_event(run, 'agent.delivery_rejected', diagnostic)
        from api.services.rental_source_facet_delivery import (
            source_facet_delivery_report,
        )
        workflows.append_event(run, 'agent.requirement_update_closure', {
            'source_message_id': message_id,
            'unresolved_targets': [target.model_dump(mode='json') for target in update_obligation.unresolved],
            'validated_update_seen': validated_update_seen,
            'business_input_pending': not factual_place_only,
            'complete': not bool(update_obligation.unresolved),
            'rejected_values_never_adopted': True,
            'source_facet_delivery': source_facet_delivery_report(answer, tools)})
        response = RentalPreferenceService(session).commit(user_id=user_id, task_id=task_id,
            client_message_id=message_id, base_revision=prepared.state.revision,
            message=message, digest=prepared.request_hash, patch=tools.patch,
            proposed_profile=tools.profile, proposed_ready=bool(answer.listing_ids),
            assistant_reply=answer.reply, model=model_name, release_id=release.id,
            fallback_used=fallback or evidence_fallback, extraction_status="unparsed" if fallback else "model",
            workflow_run_id=run_id, agent_managed=True,
            recovered_source_id=tools.recovered_input.source_message_id if tools.recovered_input else None,
            reset_reduction=tools.reset_reduction_for(tools.patch),
            **tools.current_renter_actor_binding(reset_search=tools.context_reset))
        material_question = getattr(tools, "delivered_progressive_question", None)
        from api.services.rental_advice_delivery import (
            source_advice_projection,
        )
        from api.services.rental_response_delivery import rationale_question_occurrence
        question_occurrence = rationale_question_occurrence(answer, tools) if not fallback else None
        if question_occurrence is not None and question_occurrence.delivered_in(answer.reply):
            material_question = question_occurrence.question
        if response_goal is not None:
            import hashlib

            from api.services.rental_response_delivery import (
                current_rationale_answer,
                is_retained_response,
                rationale_material_comparison_delivered,
            )
            current_reason = current_rationale_answer(tools)
            current_delivered = bool(current_reason and current_reason.model_dump(exclude={'action', 'calls'})
                == answer.model_dump(exclude={'action', 'calls'}))
            historical_delivered = is_retained_response(answer, tools)
            from api.services.rental_advice_delivery import is_canonical_source_advice
            current_delivered = current_delivered or is_canonical_source_advice(answer, tools)
            rationale_delivered = not fallback and (current_delivered or historical_delivered)
            material_delivered = rationale_delivered and rationale_material_comparison_delivered(answer, tools)
            workflows.append_event(run, 'agent.response_goal_outcome', {
                'kind': response_goal.kind, 'quote': response_goal.quote,
                'span': [response_goal.start, response_goal.end],
                'fulfilled': material_delivered,
                'rationale_delivered': rationale_delivered,
                'material_comparison_delivered': material_delivered,
                'material_comparison_status': 'delivered' if material_delivered else 'incomplete',
                'material_question_delivered': bool(question_occurrence and question_occurrence.delivered_in(answer.reply)),
                'matching_complete': False,
                'basis': 'current_revalidated_portfolio' if current_delivered else
                    'original_validated_historical_evidence' if historical_delivered else 'insufficient_evidence',
                'final_reply_sha256': hashlib.sha256(answer.reply.encode()).hexdigest(),
                'independent_of_optional_model_quote': True, 'grants_new_execution_authority': False})
        if tools.comparison_continuation or response_goal is not None:
            comparison_projection = source_advice_projection(tools, listing_ids=answer.listing_ids,
                search_paused=search_paused)
            exact = bool(comparison_projection and comparison_projection.answer.model_dump(exclude={'action','calls'})
                == answer.model_dump(exclude={'action','calls'}))
            alternative_ids = comparison_projection.compared_alternative_ids if exact else ()
            if exact and not fallback and comparison_projection.displayed_source_occurrences:
                from api.services.rental_displayed_sources import EVENT, delivery_proof
                workflows.append_event(run, EVENT, delivery_proof(comparison_projection, tools,
                    owner_id=user_id, task_id=task_id, run_id=run_id, message_id=message_id,
                    sequence=response['turn_sequence'],
                    epoch=response['turn_sequence'] if tools.context_reset else context.epoch_start_turn))
            if tools.comparison_continuation:
                workflows.append_event(run, 'agent.continued_comparison_outcome', {
                    'requested': True, 'alternative_source_ids': [str(i) for i in alternative_ids],
                    'concrete_current_comparison_delivered': exact and bool(alternative_ids or len(answer.listing_ids) > 1),
                    'matching_complete': False, 'stop_reason': tools.exploration_stop_reason,
                    'preview_or_saved_delta_is_not_completion': True,
                    'no_new_model_or_provider_calls_for_delivery': True})
        if getattr(tools, "source_advice_composed", False):
            workflows.append_event(run, "agent.source_bound_advice", {
                "policy": "rental-typed-advice-v1", "listing_ids": [str(i) for i in answer.listing_ids],
                "automatic_selection": getattr(tools, "automatic_selection_audit", None),
                "source_facts_not_free_model_prose": True, "no_new_calls": True,
                "recovered_after_generation_failure": evidence_fallback,
                "omitted_from_existing_comparison": [str(i) for i in getattr(tools, "source_advice_omitted_ids", ())],
                "similar_advertisement_family_members": [str(i) for i in getattr(tools, "source_advice_family_omitted_ids", ())],
                "outside_requested_count": [str(i) for i in getattr(tools, "source_advice_count_omitted_ids", ())],
                "omission_reason": "requested_count_bound_or_not_independently_renderable_or_similar_advertisement_family"})
        workflows.append_event(run, "agent.rental_eligibility_answers", {
            "epoch": response["turn_sequence"] if tools.context_reset else context.epoch_start_turn,
            "answers": [a.model_dump(mode="json") for a in tools.eligibility_answers],
            "authority": "owned_question_bound_user_reports_not_property_facts"})
        if material_question is not None and (answer.reply == material_question.text
                or question_occurrence is not None and question_occurrence.delivered_in(answer.reply)):
            workflows.append_event(run, "agent.rental_progressive_question", {
                "topic": material_question.topic, "signature": material_question.signature,
                "epoch": response["turn_sequence"] if tools.context_reset else context.epoch_start_turn,
                "candidate_count": len(material_question.candidate_ids),
                "source_references": list(material_question.source_references),
                "matching_completed": False})
        presentation = ("advise" if answer.intent == "update" else "preview" if answer.listing_ids and answer.intent in {"ask", "advise"}
            else "advise" if not answer.listing_ids and answer.intent == "preview" else answer.intent)
        # A bare reply may answer only an actually delivered owned question.
        # Record the exact canonical intake projection, never infer a question
        # field from arbitrary model/source prose or a failed answer.
        from api.services.rental_completion import intake_answer
        intake = readiness(tools)
        intake_questions = ()
        if (not fallback and answer.intent == 'ask' and not answer.listing_ids
                and not search_paused and not is_source_task(tools) and intake.missing_fields
                and (answer.reply == intake_answer(tools).reply
                     or completed_intake is not None and answer.reply == completed_intake.reply)):
            intake_questions = (AdvisorQuestion(field=intake.missing_fields[0],
                question=intake_answer(tools).reply, reason='Delivered canonical owned intake question.'),)
        decision = AdvisorDecision(policy_version=AGENT_POLICY_VERSION, action=presentation,
            questions=intake_questions,
            candidate_ids=tuple(str(i) for i in answer.listing_ids),
            preference_revision=response["preference_revision"], summary=answer.reply,
            model_status="fallback" if fallback or evidence_fallback else "model",
            reason_codes=((goal_blocked_reason,) if goal_blocked_reason else
                ("VALIDATED_SOURCE_CONSULTATION",) if source_consultation_fallback else
                ("VALIDATED_SOURCE_BROWSE",) if source_browse_fallback else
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
                search_request=tools.search_request, search_result=tools.search_result, advisor=decision, observed_route_ids=tools.route_refs,
                decision_by_listing_id={r.listing_id: tools.decision(r) for r in tools.search_result.listings},
                source_inspection_ids=source_inspection_ids(tools))
            additions.update(recommendation=experience.model_dump(mode="json"),
                             search_result=experience.search_result.model_dump(mode="json"))
        pool_diagnostics = assessment(tools)
        if pool_diagnostics is not None:
            from api.services.candidate_pool import unaddressed_priority_tradeoffs
            workflows.append_event(run, "agent.rental_decision_summary", {
                **pool_diagnostics.model_dump(mode="json"),
                "comparison_delivery_status": comparison_delivery_status(tools).model_dump(mode="json"),
                "unaddressed_soft_tradeoff_ids": list(unaddressed_priority_tradeoffs(answer, tools))})
        # Do not pass final prose through legacy extraction/advisor rendering.
        response = RentalPreferenceService(session).add_response_data(workflow_run_id=run_id,
                                                                     additions=additions)
        mode = {"paused": search_paused, "source_message_id": message_id}
        if (not getattr(tools, 'task_protocol', False) and not fallback
                and control == 'resume' and not search_paused and intake_deferred
                and not rejected_update and not errors):
            from api.services.legacy_intake_control import legacy_intake_resume_mode
            proof = legacy_intake_resume_mode(session, run=run, user_id=user_id,
                message=message, epoch=additions['conversation_agent']['context_epoch_start_turn'])
            if proof is not None:
                mode = proof
        workflows.append_event(run, "assistance.search_mode", mode)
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
