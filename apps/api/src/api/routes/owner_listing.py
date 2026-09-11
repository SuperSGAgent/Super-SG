from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.config import settings
from api.persistence.models import (
    Listing,
    ListingMedia,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services.llm_profiles import resolve_active_llm_profile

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

OWNER_PROMPT = """你是 Super 的房源发布顾问。通过多轮自然对话帮助房东或合法代理人完整发布新加坡房源，每轮最多问3个问题，已有信息不要重复问。
依次收集：整租或房间、完整地址/项目名、单元信息、房产类型、月租、卧室/浴室、面积、家具、可入住日期、最短租期、附近MRT/通勤、设施、宠物/访客/烹饪规则、适合人数、详细描述、联系人偏好，以及发布者确认有权发布。要求用户上传清晰室内照片，视频可选；收到“已上传图片/视频”消息后记录媒体已提供。
只有地址、租住类型、租金、卧室或房间类型、入住时间、租期、发布权确认和至少一张图片全部确认后 ready=true。不要编造缺失信息。
只输出JSON：{"reply":"回复","ready":false,"listing":{"title":"","address":"","rental_mode":"whole_unit|shared","property_type":"condominium|apartment|hdb_block|landed|other","monthly_rent_sgd":0,"bedrooms":0,"bathrooms":null,"area_sqft":null,"available_from":"YYYY-MM-DD或null","furnishing":"furnished|partially_furnished|unfurnished或null","lease_term":"","description":""}}。未完成时 listing 可为 null。"""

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


class OwnerListingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    address: str
    rental_mode: Literal["whole_unit", "shared"]
    property_type: Literal["condominium", "apartment", "hdb_block", "landed", "other"]
    monthly_rent_sgd: Decimal = Field(ge=0)
    bedrooms: int = Field(ge=0)
    bathrooms: Decimal | None = Field(default=None, ge=0)
    area_sqft: Decimal | None = Field(default=None, ge=0)
    available_from: date | None = None
    furnishing: Literal["furnished", "partially_furnished", "unfurnished"] | None = None
    lease_term: str
    description: str


class OwnerChatResponse(BaseModel):
    reply: str
    model: str
    ready: bool
    listing: dict[str, object] | None = None


class SuperIntentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class SuperIntentResponse(BaseModel):
    intent: Literal["find_home", "list_property", "unclear"]
    reply: str
    model: str


class FinalizeRequest(BaseModel):
    upload_session_id: uuid.UUID
    media_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    listing: OwnerListingDraft


def db_session():
    with SessionFactory() as session:
        yield session


@router.post("/super-intent", response_model=SuperIntentResponse)
def super_intent(
    request: SuperIntentRequest,
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> SuperIntentResponse:
    profile = resolve_active_llm_profile()
    if not profile.base_url or (profile.api_key_env and not profile.api_key):
        raise HTTPException(status_code=503, detail={"code": "LLM.NOT_CONFIGURED"})
    payload = {
        "model": profile.model,
        "messages": [
            {
                "role": "system",
                "content": '判断用户是想找房(find_home)、发布自己的房源(list_property)，还是意图不清楚(unclear)。只输出JSON：{"intent":"find_home|list_property|unclear","reply":"简短自然回复"}。不要提取或丢弃用户提供的房源信息。',
            },
            {"role": "user", "content": request.message},
        ],
        "temperature": 0,
        "max_tokens": 150,
        "response_format": {"type": "json_object"},
    }
    try:
        upstream = UrlRequest(
            f"{profile.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                **({"Authorization": f"Bearer {profile.api_key}"} if profile.api_key else {}),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(upstream, timeout=settings.LLM_TIMEOUT_SECONDS) as response:
            content = json.load(response)["choices"][0]["message"]["content"]
        return SuperIntentResponse.model_validate(
            {**json.loads(content), "model": profile.model}
        )
    except (
        HTTPError,
        URLError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise HTTPException(
            status_code=502, detail={"code": "LLM.UPSTREAM_FAILED"}
        ) from exc


@router.post("/owner-chat", response_model=OwnerChatResponse)
def owner_chat(
    request: OwnerChatRequest,
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> OwnerChatResponse:
    profile = resolve_active_llm_profile()
    if not profile.base_url or (profile.api_key_env and not profile.api_key):
        raise HTTPException(status_code=503, detail={"code": "LLM.NOT_CONFIGURED"})
    payload = {
        "model": profile.model,
        "messages": [{"role": "system", "content": OWNER_PROMPT}]
        + [item.model_dump() for item in request.messages],
        "temperature": 0.2,
        "max_tokens": settings.LLM_MAX_OUTPUT_TOKENS,
        "response_format": {"type": "json_object"},
    }
    try:
        upstream = UrlRequest(
            f"{profile.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={
                **({"Authorization": f"Bearer {profile.api_key}"} if profile.api_key else {}),
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urlopen(upstream, timeout=settings.LLM_TIMEOUT_SECONDS) as response:
            content = json.load(response)["choices"][0]["message"]["content"]
        return OwnerChatResponse.model_validate(
            {**json.loads(content), "model": profile.model}
        )
    except (
        HTTPError,
        URLError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise HTTPException(
            status_code=502, detail={"code": "LLM.UPSTREAM_FAILED"}
        ) from exc


@router.post("/listing-media")
async def upload_media(
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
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


@router.post("/owner-listings")
def finalize_listing(
    request: FinalizeRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
    session: Annotated[Session, Depends(db_session)],
) -> dict[str, object]:
    assets = session.scalars(
        select(ListingMedia).where(
            ListingMedia.id.in_(request.media_ids),
            ListingMedia.upload_session_id == request.upload_session_id,
            ListingMedia.uploader_user_id == principal.subject,
            ListingMedia.listing_id.is_(None),
        )
    ).all()
    if len(assets) != len(set(request.media_ids)) or not any(
        asset.media_type == "image" for asset in assets
    ):
        raise HTTPException(status_code=422, detail={"code": "MEDIA.IMAGE_REQUIRED"})
    source = (
        session.get(ListingSource, uuid.UUID(settings.CONVERSATIONAL_INTAKE_SOURCE_ID))
        if settings.CONVERSATIONAL_INTAKE_SOURCE_ID
        else None
    )
    if source is None:
        raise HTTPException(
            status_code=503, detail={"code": "INTAKE.SOURCE_NOT_CONFIGURED"}
        )
    draft = request.listing
    property_entity = Property(
        name=draft.title, property_type=draft.property_type, address=draft.address
    )
    session.add(property_entity)
    session.flush()
    unit = Unit(
        property_id=property_entity.id,
        bedrooms=draft.bedrooms,
        bathrooms=draft.bathrooms,
        area_sqft=draft.area_sqft,
    )
    session.add(unit)
    session.flush()
    listing = Listing(
        source_id=source.id,
        unit_id=unit.id,
        external_listing_id=f"user-{uuid.uuid4()}",
        listing_type="room" if draft.rental_mode == "shared" else "whole_unit",
        listed_at=datetime.now(UTC),
        status="active",
        asking_rent=draft.monthly_rent_sgd,
        currency="SGD",
        available_from=draft.available_from,
    )
    session.add(listing)
    session.flush()
    fields = {
        "monthly_rent_sgd": draft.monthly_rent_sgd,
        "bedrooms": draft.bedrooms,
        "bathrooms": draft.bathrooms,
        "floor_area_sqft": draft.area_sqft,
        "furnished_status": draft.furnishing,
        "availability_date": draft.available_from,
    }
    metadata = {
        "rule_set_version": "owner-chat-v1",
        "fields": {
            name: {
                "status": "PRESENT" if value is not None else "MISSING",
                "value": str(value) if value is not None else None,
                "source_fields": [name],
                "rule_id": f"owner-chat.{name}.v1",
                "issue_code": None,
            }
            for name, value in fields.items()
        },
        "issues": [],
    }
    session.add(
        ListingObservation(
            listing_id=listing.id,
            observed_at=datetime.now(UTC),
            asking_rent=draft.monthly_rent_sgd,
            currency="SGD",
            available_from=draft.available_from,
            status="active",
            bedrooms=draft.bedrooms,
            bathrooms=draft.bathrooms,
            area_sqft=draft.area_sqft,
            furnishing=draft.furnishing,
            lease_term=draft.lease_term,
            title=draft.title,
            description=draft.description,
            normalization_rule_set_version="owner-chat-v1",
            source_provenance="user_provided",
            normalization_metadata=metadata,
        )
    )
    for position, asset in enumerate(assets):
        asset.listing_id = listing.id
        asset.position = position
    session.commit()
    return {
        "listing_id": str(listing.id),
        "media_count": len(assets),
        "status": "active",
    }
