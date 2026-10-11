from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.config import settings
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
from api.persistence.models import ListingMedia
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_intake,
    authorize_listing_search,
)
from api.services.owner_listings import assess_owner_draft, publish_owner_listing

router = APIRouter(prefix="/api/v1", tags=["owner-listing"])
ALLOWED_MEDIA = {
    "image/jpeg": "image",
    "image/png": "image",
    "image/webp": "image",
    "image/heic": "image",
    "video/mp4": "video",
    "video/webm": "video",
    "video/quicktime": "video",
}


MEDIA_PROMPT = """你正在核对用户上传的新加坡出租房源媒体。只描述画面中可直接观察到的事实，例如房间类型、家具、采光、装修、设施和明显状况；视频可概括不同镜头。不要猜测地址、价格、面积、楼层或画面外设施，也不要做人脸识别。用简洁中文输出，若无法辨认请明确说明。"""


def analyze_media(
    content: bytes, content_type: str, media_type: str
) -> tuple[str | None, str]:
    if len(content) > settings.MEDIA_ANALYSIS_MAX_BYTES:
        return None, "skipped_too_large"
    key_name = settings.LLM_API_KEY_ENV.strip()
    api_key = (
        (getattr(settings, key_name, "") or os.getenv(key_name)) if key_name else ""
    )
    if not api_key or not settings.LLM_API_BASE_URL:
        return None, "unavailable"
    data_url = f"data:{content_type};base64,{base64.b64encode(content).decode('ascii')}"
    visual = (
        {"type": "image_url", "image_url": {"url": data_url}}
        if media_type == "image"
        else {"type": "video_url", "video_url": {"url": data_url, "fps": 0.5}}
    )
    payload = {
        "model": settings.LLM_VISION_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [visual, {"type": "text", "text": MEDIA_PROMPT}],
            }
        ],
        "temperature": 0.1,
        "max_tokens": 300,
    }
    try:
        upstream = UrlRequest(
            f"{settings.LLM_API_BASE_URL.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(upstream, timeout=settings.LLM_TIMEOUT_SECONDS) as response:
            result = json.load(response)["choices"][0]["message"]["content"]
        return str(result).strip(), "completed"
    except (
        HTTPError,
        URLError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ):
        return None, "failed"


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class OwnerChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    task_id: uuid.UUID | None = None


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
                    "content": "发布必需地址、正数 SGD 月租和整租/合租模式。其他未知字段用 null，不推测卧室数或房产类型。图片由服务端校验。",
                },
                *[item.model_dump() for item in request.messages],
            ],
            response_model=OwnerChatModelOutput,
            schema_name="owner_chat_response",
            temperature=0.2,
        )
        draft, issues = assess_owner_draft(generated.value.listing)
        return OwnerChatResponse(
            reply=generated.value.reply,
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


@router.post("/listing-media")
async def upload_media(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_intake)],
    x_upload_session_id: Annotated[uuid.UUID, Header()],
    x_filename: Annotated[str, Header()],
) -> dict[str, object]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    media_type = ALLOWED_MEDIA.get(content_type)
    if media_type is None:
        raise HTTPException(status_code=415, detail={"code": "MEDIA.UNSUPPORTED_TYPE"})
    content = await request.body()
    if not content or len(content) > settings.MEDIA_MAX_BYTES:
        raise HTTPException(status_code=413, detail={"code": "MEDIA.INVALID_SIZE"})
    media_id = uuid.uuid4()
    suffix = Path(x_filename).suffix.lower()[:10]
    relative = Path(str(x_upload_session_id)) / f"{media_id}{suffix}"
    root = Path(settings.MEDIA_ROOT).resolve()
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    analysis, analysis_status = analyze_media(content, content_type, media_type)
    with SessionFactory.begin() as session:
        asset = ListingMedia(
            id=media_id,
            upload_session_id=x_upload_session_id,
            uploader_user_id=principal.subject,
            media_type=media_type,
            content_type=content_type,
            original_filename=Path(x_filename).name[:255],
            storage_backend="local_dev",
            storage_bucket="listing-media",
            storage_path=str(relative),
            sha256=hashlib.sha256(content).hexdigest(),
            byte_size=len(content),
            analysis=analysis,
        )
        session.add(asset)
    return {
        "id": str(media_id),
        "media_type": media_type,
        "url": f"/media/{relative.as_posix()}",
        "analysis": analysis,
        "analysis_status": analysis_status,
    }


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
