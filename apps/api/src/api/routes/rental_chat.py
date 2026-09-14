from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.llm.contracts import LLMRuntimeError
from api.llm.releases import resolve_agent_release
from api.llm.runtime import AgentRuntime, http_status_for
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search

router = APIRouter(prefix="/api/v1", tags=["rental-chat"])


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class RentalConstraint(BaseModel):
    kind: str = Field(
        pattern="^(budget|bedrooms|area|commute|moveIn|lease|property|pets|rentalMode|household|school|workplace|mrt|amenities|furnishing|priority|media)$"
    )
    label: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=240)
    strength: str = Field(pattern="^(hard|soft)$")
    numericValue: float | None = None


class RentalChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)
    current_constraints: list[RentalConstraint] = Field(default_factory=list)
    task_id: UUID | None = None


class RentalChatModelOutput(BaseModel):
    reply: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False


class RentalChatResponse(BaseModel):
    reply: str
    model: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False
    release_id: UUID | None = None
    fallback_used: bool = False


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
    try:
        with SessionFactory.begin() as session:
            release = resolve_agent_release(
                session, user_id=principal.subject, task_id=request.task_id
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
