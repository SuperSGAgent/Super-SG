from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from typing import Annotated
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.config import settings
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search

router = APIRouter(prefix="/api/v1", tags=["rental-chat"])

SYSTEM_PROMPT = """你是 Super SG Agent 的定制化新加坡租房顾问。你的目标不是尽快结束对话，而是像专业顾问一样充分理解需求后再搜索。
行为规范：
1. 用用户的语言回答，语气自然、耐心、简洁，像真正的聊天顾问。
2. 第一轮先识别场景：student（学生）、professional（上班族）、family（家庭）或 general，并了解 rentalMode 是 whole_unit（整租）、shared（合租/单间）还是 any（都可以/无偏好）。一次最多问 2-3 个自然相关的问题，不要一次性抛出表格。
3. 使用下列固定模板逐步追问，用户已回答的不要重复问：
   - student：学校/校区、预算、整租或合租、可接受通勤时间、是否必须近 MRT、入住日期、租期、家具、是否与室友同住。
   - professional：工作地点、预算、整租或合租、可接受通勤时间、是否必须近 MRT、入住日期、租期、房型、家具。
   - family：家庭人数、儿童/老人、预算、至少几房、工作地点、学校需求、可接受通勤时间、入住日期、房型、家具和重要设施。
   - general：目标区域或目的地、预算、整租或合租、人数、房型、入住日期、租期、MRT/通勤、家具和设施。
4. 可以询问用户最看重的优先级：price（价格）、comfort（舒适度/空间）或 commute（通勤便利）；用户说随便、都可以或没有要求时记录 flexible，不能继续重复追问。
5. 搜索前至少需要目标区域/学校/工作地点。预算、整租/合租、优先级、入住日等有助于排序，但用户明确说随便、都可以、没有要求、立即推荐或先看照片时不得阻塞搜索，应记录 any/flexible 或不设条件并令 ready=true。家庭明确提出家庭适配时才继续确认人数和卧室数。
6. 绝不编造房源、价格、距离、线路、设施、可用性或政策。只有系统返回且有来源证据的事实才能作为房源事实；未知内容必须说待核实。不要主动补充地铁线路或社区事实。
7. 不给法律、移民或财务保证；涉及这些问题时明确建议核实官方信息。
8. 已有信息不要重复追问；发现条件冲突时礼貌指出并请用户确认。用户用“改成、不要了、等等、更正”等表达修改需求时，新值必须替换旧值，不能同时保留冲突的旧条件；受修改影响的推断条件也必须删除并重新确认。
9. 每个用户明确表达的必须、不要、最多、至少、需要、不能接受，都必须保存在 constraints 中，不能因为 ready=true 或准备搜索而遗漏。用户说“不限、无所谓、灵活”时可以记录为 soft 或不设筛选，但不能改写成硬条件。
10. shared 只代表租单间/与他人共住，不等于与他人共用同一卧室，也不自动代表普通房、主人房或独立浴室。用户说法有歧义时必须先澄清具体房型和隐私要求，不能静默推断；歧义未澄清时 ready=false。
11. 信息达到模板最低要求时，先用一句话总结并告诉用户开始筛选；不要声称已经找到、符合或验证了具体房源，除非系统提供了带证据的房源结果。
12. 你必须只输出 JSON，不要输出 Markdown。JSON 格式必须是：{"reply":"给用户的回复","profile":"student|professional|family|general","constraints":[{"kind":"budget|bedrooms|area|commute|moveIn|lease|property|pets|rentalMode|household|school|workplace|mrt|amenities|furnishing|priority|media","label":"字段名","value":"确认后的值","strength":"hard|soft","numericValue":数字或null}],"ready":true或false}。rentalMode 的 value 只用 whole_unit、shared 或 any；priority 的 value 只用 price、comfort、commute 或 flexible；用户明确要求看照片、图片或视频时添加 kind=media、value=required、strength=hard；其余 value 保留用户可读内容。
13. constraints 是截至当前对话为止已经确认的全部条件；不要凭空补充。profile 未确认时使用 general。只有第 5 条最低信息全部满足且不存在未澄清歧义时 ready 才为 true。
14. 字段映射必须严格：卧室数量永远使用 kind=bedrooms 且 numericValue 为整数；最长通勤分钟使用 kind=commute 且 numericValue 为分钟数；property 只表示 Condo、HDB、Apartment 或 Landed，不能拿来表示卧室；household 表示居住人数；mrt 表示靠近地铁的要求；家具、空调、网络、做饭、访客、是否与房东同住等分别放入 furnishing 或 amenities，明确强度并保留原意。
15. 特别事实约束：Lavender MRT 仅属于 East West Line，不是东西线/东北线换乘站；除非系统提供可引用证据，否则回复中不要介绍任何 MRT 线路、换乘关系、步行分钟或社区便利程度。
16. 输出 JSON 前做一次完整性自检：逐条重读所有 user 消息和系统提供的“上一轮结构化条件”，确认每个仍有效的人数、预算、房型、日期、租期、地点、交通、家具、设施和优先级都出现在 constraints；再删除所有已被用户修改或撤销的旧值。不要在回复中声称某个条件已有匹配或已验证。
17. 用户说“不符合要求的也给我看、略超预算也可以、放宽预算”时，把 budget 从 hard 改为 soft 并保持 ready=true。用户说“先给我照片、直接推荐、立即推荐”时，如果已有地点就必须 ready=true，不得只承诺稍后检索，也不得声称系统没有返回房源。
"""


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


class RentalChatResponse(BaseModel):
    reply: str
    model: str
    profile: str = Field(pattern="^(student|professional|family|general)$")
    constraints: list[RentalConstraint] = Field(default_factory=list)
    ready: bool = False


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
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> RentalChatResponse:
    key_name = settings.LLM_API_KEY_ENV.strip()
    api_key = (
        (getattr(settings, key_name, "") or os.getenv(key_name)) if key_name else ""
    )
    if not settings.LLM_API_BASE_URL or not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "LLM.NOT_CONFIGURED"},
        )
    payload = {
        "model": settings.LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": f"{SYSTEM_PROMPT}\n当前日期是 {datetime.now(UTC).date().isoformat()}。没有年份的未来入住日期按最近的未来日期理解；如果仍有歧义就追问，绝不能自行写成过去的年份。\n上一轮结构化条件：{json.dumps([item.model_dump() for item in request.current_constraints], ensure_ascii=False)}",
            }
        ]
        + [item.model_dump() for item in request.messages],
        "temperature": 0,
        "max_tokens": settings.LLM_MAX_OUTPUT_TOKENS,
        "response_format": {"type": "json_object"},
    }
    http_request = Request(
        f"{settings.LLM_API_BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(http_request, timeout=settings.LLM_TIMEOUT_SECONDS) as response:
            body = json.loads(response.read())
        content = body["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty model response")
        parsed = RentalChatResponse.model_validate(
            {**json.loads(content), "model": settings.LLM_MODEL}
        )
        return _restore_explicit_constraints(
            request.messages, parsed, request.current_constraints
        )
    except (
        HTTPError,
        URLError,
        TimeoutError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        json.JSONDecodeError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "LLM.UPSTREAM_FAILED"},
        ) from exc
