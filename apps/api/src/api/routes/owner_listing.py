from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from api.config import settings
from api.domain.media import MediaError, MediaUploadResult
from api.domain.owner_listing import (
    FinalizeRequest,
    OwnerDraft,
    OwnerFieldIssue,
    OwnerIntakeError,
    OwnerPublishResult,
)
from api.llm.contracts import LLMRuntimeError
from api.llm.releases import resolve_agent_release
from api.llm.runtime import AgentRuntime, http_status_for
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_intake,
    authorize_listing_search,
)
from api.services.media import store_upload, validate_upload
from api.services.media_analysis import analyze_media
from api.services.owner_listings import (
    assess_owner_draft,
    honest_owner_reply,
    owner_media_policy_question,
    publish_owner_listing,
    reconcile_owner_chat_facts,
)

router = APIRouter(prefix="/api/v1", tags=["owner-listing"])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class OwnerChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    task_id: uuid.UUID | None = None
    current_draft: OwnerDraft | None = None


class OwnerChatResponse(BaseModel):
    reply: str
    model: str
    ready: bool
    listing: OwnerDraft | None = None
    field_issues: tuple[OwnerFieldIssue, ...] = ()
    release_id: uuid.UUID | None = None
    fallback_used: bool = False


class OwnerChatModelOutput(BaseModel):
    reply: str
    ready: bool
    listing: dict[str, object] | None = None


class SuperIntentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    task_id: uuid.UUID | None = None


class SuperIntentResponse(BaseModel):
    intent: Literal["find_home", "list_property", "unclear"]
    reply: str
    model: str
    release_id: uuid.UUID | None = None
    fallback_used: bool = False


class SuperIntentModelOutput(BaseModel):
    intent: Literal["find_home", "list_property", "unclear"]
    reply: str


def db_session():
    with SessionFactory() as session:
        yield session


@router.post("/super-intent", response_model=SuperIntentResponse)
def super_intent(
    request: SuperIntentRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> SuperIntentResponse:
    try:
        with SessionFactory.begin() as session:
            release = resolve_agent_release(
                session, user_id=principal.subject, task_id=request.task_id
            )
        generated = AgentRuntime(release).generate_structured(
            role="intent",
            messages=[{"role": "user", "content": request.message}],
            response_model=SuperIntentModelOutput,
            schema_name="super_intent_response",
            max_output_tokens=150,
        )
        return SuperIntentResponse(
            **generated.value.model_dump(),
            model=generated.generation.model,
            release_id=release.id,
            fallback_used=generated.fallback_used,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}
        ) from exc
    except LLMRuntimeError as exc:
        raise HTTPException(
            status_code=http_status_for(exc), detail={"code": exc.code.value}
        ) from exc


@router.post("/owner-chat", response_model=OwnerChatResponse)
def owner_chat(
    request: OwnerChatRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_intake)],
) -> OwnerChatResponse:
    try:
        with SessionFactory.begin() as session:
            release = resolve_agent_release(
                session, user_id=principal.subject, task_id=request.task_id
            )
        generated = AgentRuntime(release).generate_structured(
            role="owner_intake",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "发布必需地址、正数 SGD 月租和整租/合租模式。"
                        "请自然询问最多入住人数、房东是否同住、是否明确接受两人入住、两人月租、"
                        "租金是否含水电网、能否做饭、是否独享浴室；"
                        "在 listing JSON 中使用 max_occupants、landlord_resident、"
                        "two_occupants_allowed、two_occupant_rent_sgd、"
                        "utilities_included、cooking_allowed、private_bathroom 这些准确键名。"
                        "已确认的字段记录为布尔值或正数 SGD 月租，未知用 null。"
                        "最大入住人数不能推断两人入住政策或价格。"
                        "不要从地址、图片、卧室数推断居住限制。"
                        "发布媒体的页面规则仅要求至少一张图片、视频可选；"
                        "不要自行声称示意图不合格或必须是真实室内照片。"
                    ),
                },
                *[item.model_dump() for item in request.messages],
            ],
            response_model=OwnerChatModelOutput,
            schema_name="owner_chat_response",
            temperature=0.2,
        )
        listing, unconfirmed = reconcile_owner_chat_facts(
            generated.value.listing,
            [item.content for item in request.messages if item.role == "user"],
            confirmed_draft=request.current_draft,
        )
        draft, issues = assess_owner_draft(listing)
        return OwnerChatResponse(
            reply=honest_owner_reply(
                generated.value.reply,
                unconfirmed,
                media_question=owner_media_policy_question(
                    [item.content for item in request.messages if item.role == "user"]
                ),
            ),
            listing=draft,
            ready=not issues,
            field_issues=issues,
            model=generated.generation.model,
            release_id=release.id,
            fallback_used=generated.fallback_used,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}
        ) from exc
    except LLMRuntimeError as exc:
        raise HTTPException(
            status_code=http_status_for(exc), detail={"code": exc.code.value}
        ) from exc


@router.post("/listing-media", response_model=MediaUploadResult)
async def upload_media(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_intake)],
    x_upload_session_id: Annotated[uuid.UUID, Header()],
    x_filename: Annotated[str, Header()],
) -> MediaUploadResult:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    try:
        media_type, _ = validate_upload(content_type, x_filename)
        parts, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.MEDIA_MAX_BYTES:
                raise MediaError("MEDIA.INVALID_SIZE", 413)
            parts.append(chunk)
        if not size:
            raise MediaError("MEDIA.INVALID_SIZE", 413)
        content = b"".join(parts)

        def persist_media() -> MediaUploadResult:
            analysis = analyze_media(content, content_type, media_type)
            with SessionFactory.begin() as session:
                asset = store_upload(
                    session,
                    owner=principal.subject,
                    upload_session_id=x_upload_session_id,
                    content=content,
                    content_type=content_type,
                    filename=x_filename,
                    analysis=analysis.analysis,
                )
                result = MediaUploadResult(
                    id=asset.id,
                    media_type=asset.media_type,
                    analysis=analysis.analysis,
                    analysis_status=analysis.analysis_status,
                    analysis_error_code=analysis.analysis_error_code,
                )
            return result

        return await run_in_threadpool(persist_media)
    except MediaError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail={"code": exc.code}
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail={"code": "MEDIA.UNAVAILABLE"}
        ) from exc


@router.post("/owner-listings", response_model=OwnerPublishResult)
def finalize_listing(
    request: FinalizeRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_intake)],
    session: Annotated[Session, Depends(db_session)],
) -> OwnerPublishResult:
    try:
        with session.begin():
            response = publish_owner_listing(
                session,
                owner=principal.subject,
                request=request,
                source_id=settings.CONVERSATIONAL_INTAKE_SOURCE_ID,
            )
        return response
    except OwnerIntakeError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={
                "code": exc.code,
                "field_issues": [issue.model_dump() for issue in exc.issues],
            },
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail={"code": "OWNER_INTAKE.PERSISTENCE_UNAVAILABLE"}
        ) from exc
