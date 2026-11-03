from __future__ import annotations

import logging
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from api.config import settings
from api.domain.advisor_facts import PreferenceFact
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
    WorkflowTransitionError,
)
from api.llm.contracts import LLMRuntimeError
from api.llm.releases import resolve_agent_release_plan
from api.llm.runtime import AgentRuntime, http_status_for
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_search,
    is_anonymous_principal,
    permissions_for,
)
from api.services.rental_access import (
    RentalConversationAccess,
    rental_conversation_access,
)
from api.services.rental_preferences import (
    RentalMessageIdConflictError,
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
    RentalPreferenceService,
    RentalPreferenceValidationError,
)
from api.services.workflows import RentalWorkflowService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["rental-chat"])


@router.get("/rental-chat/access", response_model=RentalConversationAccess)
def rental_chat_access(
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
    task_id: UUID | None = None,
) -> RentalConversationAccess:
    with SessionFactory() as session:
        try:
            return rental_conversation_access(session, user_id=principal.subject,
                is_guest=is_anonymous_principal(principal), task_id=task_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}) from exc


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


class RentalChatResponse(BaseModel):
    conversation_agent: AgentTurnTrace | None = None
    reply: str
    model: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False
    release_id: UUID | None = None
    fallback_used: bool = False
    extraction_status: Literal["model", "rules", "unparsed", "control"] = "model"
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
    raise HTTPException(status_code=410, detail={
        "code": "RENTAL_CHAT.LEGACY_PROTOCOL_RETIRED",
        "message": "Use task_id, client_message_id, base_preference_revision and message.",
    })


def _authoritative_rental_chat(
    request: RentalChatRequest, principal: AuthenticatedPrincipal
) -> RentalChatResponse:
    assert request.task_id is not None
    assert request.client_message_id is not None
    assert request.base_preference_revision is not None
    assert request.message is not None
    workflow_run_id: UUID | None = None
    rollout_selection = None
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
            if getattr(rollout_selection, "rollout_id", None) is not None:
                # Extraction-only shadow/canary admission is not qualification of
                # a full conversational controller. Fail closed, never run it.
                raise HTTPException(status_code=409, detail={
                    "code": "ROLLOUT.CONVERSATION_MIGRATION_REQUIRED",
                    "message": "Disable the extraction-only rollout or qualify a full-turn conversational rollout.",
                })
            from api.llm.releases import conversation_time_budget_ms
            started = RentalWorkflowService(session).start(
                user_id=principal.subject,
                task_id=request.task_id,
                client_message_id=request.client_message_id,
                request_hash=prepared.request_hash,
                expected_preference_revision=request.base_preference_revision,
                release_id=release.id,
                max_tool_calls=int(release.policy.get("max_tool_calls_per_turn") or 4),
                time_budget_ms=conversation_time_budget_ms(release,
                    default_ms=settings.WORKFLOW_TIME_BUDGET_MS,
                    lease_seconds=settings.WORKFLOW_LEASE_SECONDS),
                lease_owner=lease_owner,
                lease_seconds=settings.WORKFLOW_LEASE_SECONDS,
                exclusive_task_turn=True,
            )
            workflow_run_id = started.run.id
            if started.run.status == "completed" and started.run.response_payload:
                return RentalChatResponse.model_validate(
                    {**started.run.response_payload, "replayed": True}
                )
        from api.modules.rental import rental_module
        from api.platform.capabilities import CapabilityRegistry

        module = CapabilityRegistry([rental_module()]).for_task("find_home", enabled={"rental"})
        return RentalChatResponse.model_validate(module.run_turn(
            session_factory=SessionFactory, runtime_class=AgentRuntime, release=release,
            prepared=prepared, user_id=principal.subject, task_id=request.task_id,
            message_id=request.client_message_id, message=request.message,
            run_id=workflow_run_id, lease_owner=lease_owner,
            permissions=permissions_for(principal),
        ))
    except HTTPException:
        raise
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
