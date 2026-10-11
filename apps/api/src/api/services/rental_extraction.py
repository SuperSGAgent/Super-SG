"""Rental model wire guidance, validation telemetry and visible fallback status."""

import json
import logging
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from api.domain.preferences import PreferencePatch, PreferenceState, RentalProfile

logger = logging.getLogger(__name__)
ExtractionStatus = Literal["model", "rules", "unparsed"]


class RentalPatchModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=4000)
    profile: RentalProfile | None = None
    patch: PreferencePatch
    ready: bool = False


def preference_model_context(state: PreferenceState, message_id: str) -> str:
    schema = json.dumps(
        RentalPatchModelOutput.model_json_schema(),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (
        f"当前日期：{datetime.now(UTC).date().isoformat()}。\n"
        f"当前权威需求状态：{state.model_dump_json()}\n"
        f"当前 preference revision：{state.revision}。\n"
        f"当前消息 ID：{message_id}。\n"
        "只提取最后一条用户消息支持的 patch；历史消息仅供理解，不能复制历史 evidence。"
        "source_message_id 原样使用当前消息 ID，base_revision 原样使用当前 revision。"
        "本轮明确说‘一家三口’就是 family，并提取 household.occupants=3；‘整租两房’对应 whole_unit 和 bedrooms.minimum=2。这些只是映射示例，原文没有的条件绝不能添加。"
        "本轮未说明身份则 profile=null，即使历史提到家庭，也不要重新输出 family。"
        "每个 set 的 value 必须满足其 field 对应 JSON 类型，不能用数字字符串、对象或数组替代。"
        "location.area 使用区域原文字符串；household.occupants/bedrooms.minimum 使用整数。"
        "地点/学校/工作地点：最好/优先/尽量/prefer/ideally 表示 soft；必须/只能/must/only 表示 hard，矛盾则 clarification。evidence_text 包含强度措辞。"
        "家具保留明确原话：家具齐全/全套家具/全配家具；部分家具/半配家具；无家具/没有家具/不带家具；有家具/带家具可接受部分或全家具。"
        "家具一般、不要没有家具、不一定要家具等未知或否定表达必须 clarification；明确取消家具要求使用 remove，不能猜成 unfurnished。"
        "MRT/通勤要求必须保留为 transit.mrt / commute.max_minutes，缺证据不等于取消用户要求或已验证满足。"
        "rental_mode 只能 whole_unit/shared/any，property.type 不能代替卧室数。"
        "预算‘左右/约/around’表示 soft；明确上限/最多/不超过才是 hard。不要把 soft 擅自改成 hard。"
        "日期使用 earliest/latest，至少一个明确日期边界；有歧义才 clarification。"
        "字段缺失保留已有值，不要重复追问已确认的信息。reply 简短，把输出空间留给完整 patch。"
        "不得声称已找到房源或编造候选数量、价格、通勤和匹配结论。"
        f"\n必须满足的完整 JSON Schema：{schema}"
    )


def record_extraction_failure(code: str, issues: tuple[dict[str, str], ...]) -> None:
    # Callers provide only static codes/schema-derived paths. Never pass an
    # exception object, raw provider text, message/evidence or model credentials.
    logger.warning(
        "rental_extraction_failed code=%s issues=%s", code, json.dumps(issues)
    )


def extraction_reply(reply: str, status: ExtractionStatus, message: str) -> str:
    if status == "model" or status == "unparsed":
        return reply
    chinese = any("\u3400" <= char <= "\u9fff" for char in message)
    notice = (
        "本轮 AI 解析未通过校验，已使用你原话中可明确识别的条件继续处理；其他条件仍需确认。"
        if chinese
        else "AI parsing failed validation. I used only requirements clearly stated in your message; other details still need confirmation."
    )
    return f"{notice}\n\n{reply}"
