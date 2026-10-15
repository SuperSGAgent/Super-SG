"""One bounded advisor turn; the model chooses, the service verifies and renders facts."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime

from api.config import settings
from api.domain.preferences import PreferenceState
from api.domain.rental_advisor import (
    AdvisorDecision,
    AdvisorProposal,
    consultation_options,
    requirement_summary,
)
from api.domain.search import ListingSearchResult
from api.domain.workflows import WorkflowPhase
from api.llm.contracts import LLMRuntimeError
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import RentalPreferenceService
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings
from api.services.workflows import RentalWorkflowService


def choose_decision(
    state,
    message,
    result,
    *,
    proposal=None,
    recent_messages=(),
    model_status="not_called",
    proposal_has_inventory=True,
    previous_state=None,
):
    options = consultation_options(
        state, message=message, recent_messages=recent_messages
    )
    primary = [
        r
        for r in result.listings
        if r.advisor_group == "primary" and r.eligibility.value == "eligible"
    ]
    alternatives = [
        r
        for r in result.listings
        if r.advisor_group == "alternative" and r.eligibility.value == "eligible"
    ]
    questions = options.questions[:1]
    codes = []
    # A repeated unresolved question becomes an offer to browse or pause, not a loop.
    if questions:
        prior = [
            m.get("content", "")
            for m in recent_messages
            if m.get("role") == "assistant"
        ]
        if sum(questions[0].question in text for text in prior[-2:]) >= 2:
            questions = ()
            codes.append("QUESTION_DEFERRED")
    action = (
        "preview"
        if options.preview_requested
        else "ask"
        if questions
        else "advise"
        if options.blockers
        else "recommend"
        if primary
        else "no_suitable_candidates"
    )
    allowed = (
        tuple(
            r
            for r in result.listings
            if r.advisor_evidence is None
            or r.advisor_evidence.monthly_status != "conflict"
        )[:3]
        if action == "preview"
        else tuple(primary[:3] + alternatives[:3])
        if not options.blockers
        else ()
    )
    if proposal is not None and proposal._validation_failed:
        codes.append("PROPOSAL_REJECTED")
        proposal, model_status = None, "fallback"
    if proposal is not None:
        available_questions = {q.field: q for q in options.questions}
        valid_question = len(proposal.question_fields) <= 1 and all(
            f in available_questions for f in proposal.question_fields
        )
        valid_ids = all(
            i in {str(r.listing_id) for r in allowed} for i in proposal.candidate_ids
        )
        valid_action = proposal.action == action or (
            proposal.action == "confirm"
            and action == "ask"
            and state.pending_clarifications
        )
        if valid_question and valid_ids and valid_action:
            if proposal.question_fields and questions:
                questions = tuple(
                    available_questions[f] for f in proposal.question_fields
                )
            # The verified ranking remains authoritative. A model cannot move a
            # price/area compromise into the primary group or omit the best match.
        elif valid_question and valid_ids and not proposal_has_inventory:
            codes.append("INVENTORY_CONTEXT_APPLIED")
        else:
            codes.append("PROPOSAL_REJECTED")
            model_status = "fallback"
    summary = requirement_summary(state, message=message)
    if previous_state is not None:
        old_fields = {v.field.value: v.value for v in previous_state.values}
        new_fields = {v.field.value: v.value for v in state.values}
        if (
            old_fields.get("rental_mode") == "whole_unit"
            and new_fields.get("rental_mode") == "shared"
            and "bedrooms.minimum" in old_fields
            and "bedrooms.minimum" not in new_fields
        ):
            summary += " 已改为租房间，原整租的卧室数条件已移除；其他要求继续保留。"
    if action in {"ask", "confirm"}:
        summary += " " + " ".join(q.question + " " + q.reason for q in questions)
    elif action == "advise":
        summary += " 这项信息可以稍后再说，已有要求会保留。你可以选择先看初步候选，或稍后继续；目前还不能确认哪些房源真正适合。"
    elif action == "preview":
        summary += (
            " 以下仅供初步浏览，不代表已经符合全部要求。未确认的需求和房源资料会分别保留。"
            if allowed
            else " 当前没有可以展示的初步候选；我没有放宽你的硬条件。"
        )
    elif action == "no_suitable_candidates":
        if alternatives:
            summary += " 当前库存没有同时符合主要地点和预算偏好的已核实房源。下方是有明确取舍的备选；可以先比较是否接受这些差异。"
        elif result.needs_confirmation_total:
            if any(
                reason.code == "SOFT_LOCATION_MISSED"
                for r in result.listings
                for reason in r.match_reasons
            ) and not any(
                reason.code == "SOFT_LOCATION_MATCHED"
                for r in result.listings
                for reason in r.match_reasons
            ):
                summary += " 本轮候选中还没有核实出符合首选区域的房源。"
            summary += " 当前候选的关键资料还不充分，暂时不能作为正式推荐。"
            fields = {
                d.evidence.field
                for r in result.listings
                for d in r.screening.decisions
                if d.kind.value == "HARD"
                and d.status.value in {"UNKNOWN", "UNSUPPORTED"}
            }
            names = {
                "lease.term": "可租期限",
                "rental.privacy": "是否独享卧室",
                "price_period": "月租计价",
                "commute.max_minutes": "实际通勤",
                "monthly_rent_sgd": "月租费用",
                "max_occupants": "可入住人数",
                "bedrooms": "卧室数",
                "policy.cooking": "做饭限制",
                "policy.pets": "宠物限制",
                "policy.visitors": "访客限制",
            }
            missing = list(
                dict.fromkeys(names.get(f, "必要居住条件") for f in sorted(fields))
            )
            if missing:
                summary += " 房源侧需要核实：" + "、".join(missing[:4]) + "。"
            summary += " 你的要求已记下，不需要重复提供。你可以先看明确标注的初步候选，再选择值得进一步核实的房源。"
        else:
            summary += " 当前库存没有符合这些要求的可用候选，这不代表整个市场都没有。你希望保留目前范围，还是讨论其他区域或预算取舍？调整前我会与你确认。"
    elif action == "recommend":
        summary += f" 我先选出 {len(primary[:3])} 套供你比较，逐套列出适合的原因和需要留意的地方。你更想进一步了解哪一套？"
    if model_status == "fallback":
        summary += " 本轮顾问提案未能可靠完成，以上依据已确认需求和房源资料整理。"
    return AdvisorDecision(
        action=action,
        questions=questions if action in {"ask", "confirm"} else (),
        blockers=options.blockers,
        candidate_ids=tuple(str(r.listing_id) for r in allowed),
        reason_codes=tuple(codes),
        model_status=model_status,
        preference_revision=state.revision,
        summary=summary,
    )


def advisor_prompt(state, message, result, history):
    options = consultation_options(state, message=message, recent_messages=history)
    # Do not transmit listing descriptions/contact text as instructions. The
    # model receives IDs, verified metrics, categories and closed reason codes.
    packet = [
        {
            "id": str(r.listing_id),
            "group": r.advisor_group,
            "monthly_rent": str(r.monthly_rent_sgd)
            if r.monthly_rent_sgd is not None
            else None,
            "facts": [
                {"field": d.evidence.field, "status": d.status.value}
                for d in r.screening.decisions
            ],
        }
        for r in result.listings[:50]
    ]
    return json.dumps(
        {
            "instruction": "你是租房顾问。根据已确认需求、关键缺口和候选证据选择下一步。不要按固定问卷；不重复问已知/不限/拒答字段。只输出给定schema，引用已有字段和候选ID。不得改需求或编价格路线。每次最多一个关键问题。初步浏览仅在用户主动要求时。",
            "state": state.model_dump(mode="json"),
            "options": options.model_dump(mode="json"),
            "candidates": packet,
            "schema": AdvisorProposal.model_json_schema(),
        },
        ensure_ascii=False,
    )


def run_advisor_turn(
    *,
    session,
    user_id,
    task_id,
    run,
    response,
    message,
    recent_messages,
    release,
    runtime_class,
    permissions,
    proposal=None,
    model_calls_used=1,
    previous_state=None,
):
    state = PreferenceState.model_validate(response["preference_state"])
    options = consultation_options(
        state, message=message, recent_messages=recent_messages
    )
    workflows = RentalWorkflowService(session)
    request = search_request_for_preferences(state)
    result = ListingSearchResult(
        rule_set_version=request.rule_set_version, total=0, listings=()
    )
    if options.can_query_inventory:
        workflows.transition(
            run, WorkflowPhase.QUERYING, reason="advisor_inventory_context"
        )
        tool = workflows.authorize_tool(
            run,
            tool_name="listings.search",
            proposal_id="canonical-candidate-search",
            parameters={"request": request.model_dump(mode="json")},
            permissions=permissions,
            expected_preference_revision=state.revision,
        )
        result = search_listings(session, request)
        workflows.succeed_sync_tool(
            run,
            tool,
            result={
                "candidate_count": result.total,
                "rule_set_version": result.rule_set_version,
            },
            result_preference_revision=state.revision,
        )
        workflows.transition(
            run, WorkflowPhase.COMPARING, reason="advisor_context_available"
        )
    model_status = "model" if proposal is not None else "not_called"
    proposal_has_inventory = False
    # Respect the existing release's model-call budget. The initial extraction
    # can carry an advisor proposal when only one call is allowed.
    remaining = (run.deadline_at - datetime.now(UTC)).total_seconds()
    if (
        int(release.policy.get("max_calls_per_turn") or 1) > model_calls_used
        and remaining > settings.LLM_TIMEOUT_SECONDS + 1
        and run.tool_calls_used < run.max_tool_calls
    ):
        try:
            prompt = advisor_prompt(state, message, result, recent_messages)
            bounded_release = replace(
                release,
                fallback=None,
                behavior={
                    **release.behavior,
                    "prompts": {
                        **release.behavior.get("prompts", {}),
                        "rental_intake": "Select a grounded rental advisor action. Return only the requested JSON schema.",
                    },
                },
            )
            run.tool_calls_used += 1
            generated = runtime_class(bounded_release).generate_structured(
                role="rental_intake",
                messages=[
                    {"role": "system", "content": prompt},
                    *recent_messages,
                    {"role": "user", "content": message},
                ],
                response_model=AdvisorProposal,
                schema_name="rental_advisor_decision",
                temperature=0,
            )
            proposal = AdvisorProposal.model_validate(generated.value)
            proposal_has_inventory = True
            workflows.record_model_result(
                run,
                model=generated.generation.model,
                fallback_used=False,
                usage=asdict(generated.generation.usage),
            )
            model_status = "model"
        except (LLMRuntimeError, ValueError):
            proposal, model_status = None, "fallback"
    decision = choose_decision(
        state,
        message,
        result,
        proposal=proposal,
        recent_messages=recent_messages,
        model_status=model_status,
        proposal_has_inventory=proposal_has_inventory,
        previous_state=previous_state,
    )
    recommendation = RecommendationService(session).build_and_store(
        user_id=user_id,
        task_id=task_id,
        workflow_run_id=run.id,
        state=state,
        search_request=request,
        search_result=result,
        advisor=decision,
    )
    # Internal search results never bypass the selected user-facing action.
    response = RentalPreferenceService(session).add_response_data(
        workflow_run_id=run.id,
        additions={
            "advisor": decision.model_dump(mode="json"),
            "search_result": recommendation.search_result.model_dump(mode="json"),
            "recommendation": recommendation.json_payload(),
            "ready": decision.action
            in {"recommend", "preview", "no_suitable_candidates"},
        },
        assistant_reply=decision.summary,
    )
    workflows.append_event(
        run,
        "advisor.completed",
        {
            "policy_version": decision.policy_version,
            "action": decision.action,
            "reason_codes": list(decision.reason_codes),
            "model_status": decision.model_status,
            "preference_revision": state.revision,
        },
    )
    workflows.transition(
        run, WorkflowPhase.RESPONDING, reason="advisor_response_prepared"
    )
    return response
