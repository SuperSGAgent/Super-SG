from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from api.config import settings
from api.domain.conversation_agent import AgentTurnTrace
from api.domain.preferences import (
    PreferenceState,
)
from api.domain.recommendations import RecommendationExperience
from api.domain.rental_advisor import AdvisorDecision
from api.domain.search import ListingSearchResult
from api.domain.workflows import (
    ToolParameterError,
    ToolPermissionError,
    UnknownToolError,
    WorkflowBudgetError,
    WorkflowConflictError,
    WorkflowInProgressError,
    WorkflowNotFoundError,
    WorkflowPhase,
    WorkflowTransitionError,
)
from api.llm.contracts import GenerationUsage, LLMErrorCode, LLMRuntimeError
from api.llm.releases import resolve_agent_release, resolve_agent_release_plan
from api.llm.runtime import AgentRuntime, http_status_for
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_search,
    permissions_for,
)
from api.services.preference_trace import patch_checkpoint, state_checkpoint
from api.services.rental_advisor import run_advisor_turn
from api.services.rental_extraction import (
    ExtractionStatus,
    RentalPatchModelOutput,
    explicit_preview_control,
    preference_model_context,
    record_extraction_failure,
    recover_model_preferences,
)
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_preferences import (
    RentalMessageIdConflictError,
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
    RentalPreferenceService,
    RentalPreferenceValidationError,
)
from api.services.rental_wire import CompactRentalOutput
from api.services.rollouts import record_observation
from api.services.workflows import RentalWorkflowService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["rental-chat"])


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class RentalConstraint(BaseModel):
    kind: str = Field(
        pattern="^(budget|bedrooms|area|commute|moveIn|lease|property|pets|rentalMode|household|school|workplace|destination|frequency|mrt|amenities|furnishing|priority|media|privacy)$"
    )
    label: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=240)
    strength: str = Field(pattern="^(hard|soft)$")
    numericValue: float | None = None
    field: str | None = None
    sourceMessageId: str | None = None


class RentalChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list, max_length=30)
    current_constraints: list[RentalConstraint] = Field(default_factory=list)
    task_id: UUID | None = None
    client_message_id: str | None = Field(default=None, min_length=1, max_length=128)
    base_preference_revision: int | None = Field(default=None, ge=0)
    message: str | None = Field(default=None, min_length=1, max_length=4000)


class RentalChatModelOutput(BaseModel):
    reply: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False


from api.domain.advisor_facts import PreferenceFact


class RentalChatResponse(BaseModel):
    conversation_agent: AgentTurnTrace | None = None
    reply: str
    model: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False
    release_id: UUID | None = None
    fallback_used: bool = False
    extraction_status: ExtractionStatus = "model"
    preference_revision: int | None = None
    preference_state: PreferenceState | None = None
    preference_facts: list[PreferenceFact] = Field(default_factory=list)
    client_message_id: str | None = None
    turn_sequence: int | None = None
    replayed: bool = False
    workflow_run_id: UUID | None = None
    search_result: ListingSearchResult | None = None
    recommendation: RecommendationExperience | None = None
    advisor: AdvisorDecision | None = None


def _restore_explicit_constraints(
    messages: list[ChatMessage],
    response: RentalChatResponse,
    current_constraints: list[RentalConstraint] | None = None,
) -> RentalChatResponse:
    """Restore critical literal requirements occasionally dropped by the LLM.

    This is deliberately narrow. It only handles requirements with an
    unambiguous literal signal, and respects the user's latest cancellation.
    """
    user_text = "\n".join(item.content for item in messages if item.role == "user")
    user_messages = [item.content for item in messages if item.role == "user"]
    latest_user_text = user_messages[-1] if user_messages else ""
    kinds = {item.kind for item in response.constraints}

    # A media-only follow-up means "show the results now", not "forget the
    # requirements and start over". Preserve the prior structured snapshot.
    if current_constraints and re.search(
        r"先.{0,4}(?:图片|照片|视频)|直接推荐|立即推荐|马上推荐|^\s*(?:都可以|都行|随便|没有要求|无所谓)[。！!]?\s*$|不符合.{0,8}(?:也|都).{0,4}(?:看|推荐)",
        latest_user_text,
        re.IGNORECASE,
    ):
        by_kind = {item.kind: item for item in current_constraints}
        by_kind.update({item.kind: item for item in response.constraints})
        response.constraints = list(by_kind.values())
        kinds = set(by_kind)

    wants_immediate_results = bool(
        re.search(
            r"随便.{0,8}推荐|直接推荐|立即推荐|马上推荐|先.{0,4}(?:图片|照片|视频)",
            latest_user_text,
            re.IGNORECASE,
        )
    )
    has_location = any(
        item.kind in {"area", "school", "workplace"} for item in response.constraints
    )
    if re.fullmatch(
        r"\s*(?:都可以|都行|随便|没有要求|无所谓)[。！!]?\s*", latest_user_text
    ):
        response.constraints = [
            item
            for item in response.constraints
            if item.kind not in {"rentalMode", "priority"}
        ]
        response.constraints.extend(
            [
                RentalConstraint(
                    kind="rentalMode",
                    label="租住模式",
                    value="any",
                    strength="soft",
                ),
                RentalConstraint(
                    kind="priority",
                    label="推荐优先级",
                    value="flexible",
                    strength="soft",
                ),
            ]
        )
        response.ready = has_location
        kinds.update({"rentalMode", "priority"})
    if wants_immediate_results and has_location:
        if "rentalMode" not in kinds:
            response.constraints.append(
                RentalConstraint(
                    kind="rentalMode",
                    label="租住模式",
                    value="any",
                    strength="soft",
                )
            )
        if "priority" not in kinds:
            response.constraints.append(
                RentalConstraint(
                    kind="priority",
                    label="推荐优先级",
                    value="flexible",
                    strength="soft",
                )
            )
        response.ready = True

    if re.search(
        r"不符合.{0,8}(?:也|都).{0,4}(?:看|推荐)|略超预算|超预算.{0,6}(?:也可以|可接受)|放宽预算",
        latest_user_text,
        re.IGNORECASE,
    ):
        response.constraints = [
            item.model_copy(update={"strength": "soft"})
            if item.kind == "budget"
            else item
            for item in response.constraints
        ]
        response.ready = has_location

    mentions_mrt = bool(re.search(r"\bMRT\b|地铁", user_text, re.IGNORECASE))
    latest_mrt_text = next(
        (
            text
            for text in reversed(user_messages)
            if re.search(r"\bMRT\b|地铁", text, re.IGNORECASE)
        ),
        "",
    )
    cancels_mrt = bool(
        re.search(
            r"(?:不需要|不要|不必).{0,8}(?:MRT|地铁)|(?:MRT|地铁).{0,8}(?:不重要|无所谓|不限)",
            latest_mrt_text,
            re.IGNORECASE,
        )
    )
    if mentions_mrt and not cancels_mrt and "mrt" not in kinds:
        response.constraints.append(
            RentalConstraint(
                kind="mrt",
                label="靠近 MRT",
                value="需要靠近 MRT",
                strength="hard",
            )
        )

    mentions_media = bool(
        re.search(r"图片|照片|视频|photo|image|video", user_text, re.IGNORECASE)
    )
    latest_media_text = next(
        (
            text
            for text in reversed(user_messages)
            if re.search(r"图片|照片|视频|photo|image|video", text, re.IGNORECASE)
        ),
        "",
    )
    requires_media = bool(
        re.search(
            r"必须|只看|要看|给我看|需要|must|only", latest_media_text, re.IGNORECASE
        )
    )
    cancels_media = bool(
        re.search(
            r"(?:不需要|不要|不看).{0,8}(?:图片|照片|视频|photo|image|video)",
            latest_media_text,
            re.IGNORECASE,
        )
    )
    if mentions_media and requires_media and not cancels_media and "media" not in kinds:
        response.constraints.append(
            RentalConstraint(
                kind="media",
                label="房源媒体",
                value="required",
                strength="hard",
            )
        )
    return response


@router.post("/rental-chat", response_model=RentalChatResponse)
def rental_chat(
    request: RentalChatRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> RentalChatResponse:
    authoritative_fields = (
        request.task_id,
        request.client_message_id,
        request.base_preference_revision,
        request.message,
    )
    if any(item is not None for item in authoritative_fields):
        if not all(item is not None for item in authoritative_fields):
            raise HTTPException(
                status_code=422,
                detail={"code": "PREFERENCE.AUTHORITATIVE_REQUEST_INCOMPLETE"},
            )
        return _authoritative_rental_chat(request, principal)
    if not request.messages:
        raise HTTPException(
            status_code=422, detail={"code": "RENTAL_CHAT.MESSAGES_REQUIRED"}
        )
    return _legacy_rental_chat(request, principal)


def _authoritative_rental_chat(
    request: RentalChatRequest, principal: AuthenticatedPrincipal
) -> RentalChatResponse:
    assert request.task_id is not None
    assert request.client_message_id is not None
    assert request.base_preference_revision is not None
    assert request.message is not None
    workflow_run_id: UUID | None = None
    rollout_selection = None
    generation_started: float | None = None
    lease_owner = f"api:{uuid4()}"
    try:
        with SessionFactory.begin() as session:
            service = RentalPreferenceService(session)
            prepared = service.prepare(
                user_id=principal.subject,
                task_id=request.task_id,
                client_message_id=request.client_message_id,
                base_revision=request.base_preference_revision,
                message=request.message,
            )
            if prepared.replay_response is not None:
                return RentalChatResponse.model_validate(
                    {**prepared.replay_response, "replayed": True}
                )
            rollout_selection = resolve_agent_release_plan(
                session, user_id=principal.subject, task_id=request.task_id
            )
            release = rollout_selection.served
            from api.services.conversation_transport import conversation_enabled

            model_led = conversation_enabled(release)
            started = RentalWorkflowService(session).start(
                user_id=principal.subject,
                task_id=request.task_id,
                client_message_id=request.client_message_id,
                request_hash=prepared.request_hash,
                expected_preference_revision=request.base_preference_revision,
                release_id=release.id,
                max_tool_calls=int(release.policy.get("max_tool_calls_per_turn") or 4),
                time_budget_ms=settings.WORKFLOW_TIME_BUDGET_MS,
                lease_owner=lease_owner,
                lease_seconds=settings.WORKFLOW_LEASE_SECONDS,
                exclusive_task_turn=model_led,
            )
            workflow_run_id = started.run.id
            if started.run.status == "completed" and started.run.response_payload:
                return RentalChatResponse.model_validate(
                    {**started.run.response_payload, "replayed": True}
                )
        if model_led:
            from api.services.conversation_agent import run_conversation_turn

            return RentalChatResponse.model_validate(run_conversation_turn(
                session_factory=SessionFactory, runtime_class=AgentRuntime, release=release,
                prepared=prepared, user_id=principal.subject, task_id=request.task_id,
                message_id=request.client_message_id, message=request.message,
                run_id=workflow_run_id, lease_owner=lease_owner,
                permissions=permissions_for(principal),
            ))
        compact = not release.managed
        context = preference_model_context(
            prepared.state, request.client_message_id, compact=compact
        )
        generation_started = monotonic()
        model_error_code: str | None = None
        model_issues: tuple[dict[str, str], ...] = ()
        model_proposal_patch = None
        try:
            generated = AgentRuntime(release).generate_structured(
                role="rental_intake",
                prompt_role="preference_patch_compact"
                if compact
                else "preference_patch",
                messages=[
                    {"role": "system", "content": context},
                    *prepared.recent_messages,
                    {"role": "user", "content": request.message},
                ],
                response_model=CompactRentalOutput
                if compact
                else RentalPatchModelOutput,
                schema_name="rental_preference_patch",
                temperature=0,
            )
            output = (
                generated.value.canonical(request.client_message_id)
                if isinstance(generated.value, CompactRentalOutput)
                else RentalPatchModelOutput.model_validate(generated.value)
            )
            generation_model = generated.generation.model
            model_proposal_patch = output.patch.model_copy(deep=True)
            generation_usage = generated.generation.usage
            generation_fallback_used = generated.fallback_used
        except LLMRuntimeError as exc:
            if exc.code not in {
                LLMErrorCode.MALFORMED_RESPONSE,
                LLMErrorCode.TIMEOUT,
                LLMErrorCode.UPSTREAM_FAILED,
                LLMErrorCode.RATE_LIMITED,
            }:
                raise
            fallback = evidence_only_preference_fallback(
                message=request.message,
                client_message_id=request.client_message_id,
                state=prepared.state,
            )
            output = RentalPatchModelOutput(
                reply=fallback.reply,
                profile=fallback.profile,
                patch=fallback.patch,
                ready=fallback.ready,
            )
            generation_model = release.primary.model
            generation_usage = GenerationUsage()
            generation_fallback_used = True
            model_error_code = exc.code.value
            model_issues = exc.validation_issues or (
                {"path": "$", "reason": "invalid_response"},
            )
        # Preserve transport/proposal evidence independently of the atomic
        # preference commit; a later recovery failure must not erase its cause.
        with SessionFactory.begin() as session:
            workflow_service = RentalWorkflowService(session)
            run = workflow_service.owned_run(
                user_id=principal.subject, run_id=workflow_run_id, lock=True
            )
            if run.lease_owner != lease_owner or run.status != "running":
                raise WorkflowConflictError("workflow lease changed")
            workflow_service.record_model_result(
                run,
                model=generation_model,
                fallback_used=generation_fallback_used,
                usage={
                    "input_tokens": generation_usage.input_tokens,
                    "output_tokens": generation_usage.output_tokens,
                    "total_tokens": generation_usage.total_tokens,
                },
            )
            workflow_service.append_event(
                run, "preferences.proposed",
                {"authority": "unverified_model_proposal", **patch_checkpoint(model_proposal_patch)},
            )
        if model_error_code is None:
            output, model_issues = recover_model_preferences(
                output,
                state=prepared.state,
                message=request.message,
                client_message_id=request.client_message_id,
            )
            if model_issues:
                generation_fallback_used = True
                model_error_code = "PREFERENCE.PATCH_REJECTED"
        if model_error_code is not None:
            record_extraction_failure(model_error_code, model_issues)
        generation_latency_ms = round((monotonic() - generation_started) * 1000)
        rollout_observation: dict[str, object] | None = None
        if rollout_selection.rollout_id and rollout_selection.mode == "canary":
            rollout_observation = {
                "release_id": release.id,
                "mode": "canary",
                "model": generation_model,
                "success": model_error_code is None,
                "latency_ms": generation_latency_ms,
                "total_tokens": generation_usage.total_tokens,
                "input_tokens": generation_usage.input_tokens,
                "output_tokens": generation_usage.output_tokens,
                "error_code": model_error_code,
            }
        elif rollout_selection.rollout_id and rollout_selection.shadow is not None:
            shadow_started = monotonic()
            try:
                shadow_result = AgentRuntime(
                    rollout_selection.shadow
                ).generate_structured(
                    role="rental_intake",
                    prompt_role="preference_patch",
                    messages=[
                        {"role": "system", "content": context},
                        *prepared.recent_messages,
                        {"role": "user", "content": request.message},
                    ],
                    response_model=RentalPatchModelOutput,
                    schema_name="rental_preference_patch",
                    temperature=0,
                )
                rollout_observation = {
                    "release_id": rollout_selection.shadow.id,
                    "mode": "shadow",
                    "model": shadow_result.generation.model,
                    "success": True,
                    "latency_ms": round((monotonic() - shadow_started) * 1000),
                    "total_tokens": shadow_result.generation.usage.total_tokens,
                    "input_tokens": shadow_result.generation.usage.input_tokens,
                    "output_tokens": shadow_result.generation.usage.output_tokens,
                    "error_code": None,
                }
            except LLMRuntimeError as shadow_error:
                rollout_observation = {
                    "release_id": rollout_selection.shadow.id,
                    "mode": "shadow",
                    "model": rollout_selection.shadow.primary.model,
                    "success": False,
                    "latency_ms": round((monotonic() - shadow_started) * 1000),
                    "total_tokens": None,
                    "input_tokens": None,
                    "output_tokens": None,
                    "error_code": shadow_error.code.value,
                }
        with SessionFactory.begin() as session:
            workflow_service = RentalWorkflowService(session)
            run = workflow_service.owned_run(
                user_id=principal.subject, run_id=workflow_run_id, lock=True
            )
            if rollout_observation and rollout_selection.rollout_id:
                release_id = rollout_observation["release_id"]
                if release_id is not None:
                    record_observation(
                        session,
                        rollout_id=rollout_selection.rollout_id,
                        workflow_run_id=workflow_run_id,
                        task_id=request.task_id,
                        release_id=release_id,
                        mode=str(rollout_observation["mode"]),
                        model=str(rollout_observation["model"]),
                        success=bool(rollout_observation["success"]),
                        latency_ms=int(rollout_observation["latency_ms"]),
                        total_tokens=rollout_observation["total_tokens"],
                        input_tokens=rollout_observation["input_tokens"],
                        output_tokens=rollout_observation["output_tokens"],
                        error_code=rollout_observation["error_code"],
                    )
            workflow_service.append_event(
                run, "preferences.recovered",
                {"error_code": model_error_code, "issues": list(model_issues),
                 **patch_checkpoint(output.patch)},
            )
            if model_error_code is not None:
                workflow_service.append_event(
                    run,
                    "model.fallback_applied",
                    {
                        "error_code": model_error_code,
                        "strategy": "evidence_only_v2",
                        "issues": list(model_issues),
                    },
                )
            control = explicit_preview_control(
                request.message, request.base_preference_revision
            )
            if control is not None:
                output = control
                workflow_service.append_event(
                    run, "conversation.preview_control", {"preference_changes": False}
                )
            workflow_service.transition(
                run, WorkflowPhase.VALIDATING, reason="model_patch_proposed"
            )
            tool_run = workflow_service.authorize_tool(
                run,
                tool_name="preferences.apply_patch",
                proposal_id="model-preference-patch",
                parameters={
                    "patch": output.patch.model_dump(mode="json"),
                    "proposed_profile": output.profile.value
                    if output.profile
                    else None,
                    "proposed_ready": output.ready,
                },
                permissions=permissions_for(principal),
                expected_preference_revision=request.base_preference_revision,
            )
            response = RentalPreferenceService(session).commit(
                user_id=principal.subject,
                task_id=request.task_id,
                client_message_id=request.client_message_id,
                base_revision=request.base_preference_revision,
                message=request.message,
                digest=prepared.request_hash,
                patch=output.patch,
                proposed_profile=output.profile,
                proposed_ready=output.ready,
                assistant_reply=output.reply,
                model=generation_model,
                release_id=release.id,
                fallback_used=generation_fallback_used,
                extraction_status="control"
                if control is not None
                else (
                    "rules"
                    if output.patch.operations or output.patch.clarifications
                    else "unparsed"
                )
                if model_error_code
                else "model",
                workflow_run_id=workflow_run_id,
            )
            workflow_service.succeed_sync_tool(
                run,
                tool_run,
                result={
                    "changed_fields": [
                        item.field.value for item in output.patch.operations
                    ],
                    "ready": response["ready"],
                },
                result_preference_revision=response["preference_revision"],
            )
            workflow_service.append_event(
                run, "preferences.committed",
                state_checkpoint(PreferenceState.model_validate(response["preference_state"])),
            )
            response = run_advisor_turn(
                session=session,
                user_id=principal.subject,
                task_id=request.task_id,
                run=run,
                response=response,
                message=request.message,
                recent_messages=prepared.recent_messages,
                release=release,
                runtime_class=AgentRuntime,
                permissions=permissions_for(principal),
                proposal=output.advisor,
                previous_state=prepared.state,
                model_calls_used=(
                    2
                    if generation_fallback_used
                    or (model_error_code and release.fallback)
                    else 1
                )
                + (1 if rollout_selection.shadow is not None else 0),
            )
            workflow_service.complete_run(
                run,
                response_payload=response,
                resulting_preference_revision=response["preference_revision"],
            )
        return RentalChatResponse.model_validate(response)
    except RentalPreferenceNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}
        ) from exc
    except RentalPreferenceRevisionConflictError as exc:
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code="PREFERENCE.REVISION_CONFLICT",
            retryable=False,
        )
        raise HTTPException(
            status_code=409, detail={"code": "PREFERENCE.REVISION_CONFLICT"}
        ) from exc
    except RentalMessageIdConflictError as exc:
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code="PREFERENCE.MESSAGE_ID_REUSED",
            retryable=False,
        )
        raise HTTPException(
            status_code=409, detail={"code": "PREFERENCE.MESSAGE_ID_REUSED"}
        ) from exc
    except RentalPreferenceValidationError as exc:
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code="PREFERENCE.PATCH_REJECTED",
            retryable=False,
        )
        raise HTTPException(
            status_code=422, detail={"code": "PREFERENCE.PATCH_REJECTED"}
        ) from exc
    except LLMRuntimeError as exc:
        if (
            rollout_selection is not None
            and rollout_selection.rollout_id is not None
            and rollout_selection.mode == "canary"
            and workflow_run_id is not None
        ):
            try:
                with SessionFactory.begin() as session:
                    record_observation(
                        session,
                        rollout_id=rollout_selection.rollout_id,
                        workflow_run_id=workflow_run_id,
                        task_id=request.task_id,
                        release_id=rollout_selection.served.id,
                        mode="canary",
                        model=rollout_selection.served.primary.model,
                        success=False,
                        structured_success=False,
                        latency_ms=round((monotonic() - generation_started) * 1000)
                        if generation_started is not None
                        else 0,
                        input_tokens=None,
                        output_tokens=None,
                        total_tokens=None,
                        error_code=exc.code.value,
                    )
            except SQLAlchemyError:
                pass
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code=exc.code.value,
            retryable=exc.retryable,
        )
        raise HTTPException(
            status_code=http_status_for(exc), detail={"code": exc.code.value}
        ) from exc
    except WorkflowInProgressError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "workflow_run_id": str(exc)},
        ) from exc
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except (
        WorkflowBudgetError,
        WorkflowConflictError,
        WorkflowTransitionError,
    ) as exc:
        _fail_workflow(
            principal.subject, workflow_run_id, expected_lease_owner=lease_owner, code=exc.code, retryable=False
        )
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc
    except (UnknownToolError, ToolPermissionError, ToolParameterError) as exc:
        _fail_workflow(
            principal.subject, workflow_run_id, expected_lease_owner=lease_owner, code=exc.code, retryable=False
        )
        raise HTTPException(status_code=422, detail={"code": exc.code}) from exc
    except SQLAlchemyError as exc:
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code="WORKFLOW.PERSISTENCE_FAILED",
            retryable=True,
        )
        raise HTTPException(
            status_code=500, detail={"code": "WORKFLOW.PERSISTENCE_FAILED"}
        ) from exc

    except Exception as exc:
        # Internal producer/validator failures must not leave a live run lease.
        # Do not expose validation inputs (which may contain user data) to clients.
        logger.error("Rental workflow failed internally: %s", type(exc).__name__)
        _fail_workflow(
            principal.subject,
            workflow_run_id,
            expected_lease_owner=lease_owner,
            code="WORKFLOW.INTERNAL_ERROR",
            retryable=True,
        )
        raise HTTPException(
            status_code=500, detail={"code": "WORKFLOW.INTERNAL_ERROR"}
        ) from exc


def _fail_workflow(
    user_id: str,
    workflow_run_id: UUID | None,
    *,
    code: str,
    retryable: bool,
    expected_lease_owner: str,
) -> None:
    if workflow_run_id is None:
        return
    try:
        with SessionFactory.begin() as session:
            service = RentalWorkflowService(session)
            run = service.owned_run(user_id=user_id, run_id=workflow_run_id, lock=True)
            if run.lease_owner != expected_lease_owner:
                return  # An expired attempt cannot fail a newer lease owner.
            service.fail_run(run, code=code, retryable=retryable)
    except WorkflowNotFoundError:
        return


def _legacy_rental_chat(
    request: RentalChatRequest, principal: AuthenticatedPrincipal
) -> RentalChatResponse:
    try:
        with SessionFactory.begin() as session:
            release = resolve_agent_release(
                session, user_id=principal.subject, task_id=None
            )
        previous = [item.model_dump() for item in request.current_constraints]
        system_context = (
            f"当前日期是 {datetime.now(UTC).date().isoformat()}。没有年份的未来入住日期按最近的未来日期理解；"
            f"如果仍有歧义就追问，绝不能自行写成过去的年份。\n上一轮结构化条件：{previous!r}"
        )
        generated = AgentRuntime(release).generate_structured(
            role="rental_intake",
            messages=[
                {"role": "system", "content": system_context},
                *[item.model_dump() for item in request.messages],
            ],
            response_model=RentalChatModelOutput,
            schema_name="rental_chat_response",
            temperature=0,
        )
        parsed = RentalChatResponse(
            **generated.value.model_dump(),
            model=generated.generation.model,
            release_id=release.id,
            fallback_used=generated.fallback_used,
        )
        return _restore_explicit_constraints(
            request.messages, parsed, request.current_constraints
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}
        ) from exc
    except LLMRuntimeError as exc:
        raise HTTPException(
            status_code=http_status_for(exc),
            detail={"code": exc.code.value},
        ) from exc
