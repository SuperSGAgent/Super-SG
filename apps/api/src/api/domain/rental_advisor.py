"""Evidence-bound consultation choices, independent of HTTP and model providers."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from api.domain.preference_display import boolean_preference_display
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState, linked_total_budgets

POLICY_VERSION = "advisor-policy-v12"
Action = Literal[
    "ask", "confirm", "advise", "recommend", "preview", "no_suitable_candidates"
]


class AdvisorModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdvisorQuestion(AdvisorModel):
    field: F
    question: str
    reason: str
    material: bool = True


class ConsultationOptions(AdvisorModel):
    can_query_inventory: bool = False
    can_recommend: bool = False
    preview_requested: bool = False
    blockers: tuple[F, ...] = ()
    questions: tuple[AdvisorQuestion, ...] = ()
    declined: tuple[F, ...] = ()


class AdvisorProposal(AdvisorModel):
    _validation_failed: bool = PrivateAttr(default=False)
    action: Action
    question_fields: tuple[F, ...] = Field(default=(), max_length=2)
    candidate_ids: tuple[str, ...] = Field(default=(), max_length=3)
    advice: Literal["clarify", "compare", "inventory_gap", "evidence_gap", "defer"] = (
        "clarify"
    )


class AdvisorDecision(AdvisorModel):
    policy_version: str = POLICY_VERSION
    action: Action
    questions: tuple[AdvisorQuestion, ...] = ()
    blockers: tuple[F, ...] = ()
    candidate_ids: tuple[str, ...] = ()
    reason_codes: tuple[str, ...] = ()
    model_status: Literal["model", "fallback", "not_called"] = "not_called"
    preference_revision: int
    summary: str
    question_context_signature: str | None = None
    affected_candidate_count: int = 0


QUESTIONS = {
    F.LANDLORD_RESIDENT_ACCEPTED: (
        "关于屋主同住，你是不能接受，还是可以考虑？",
        "只确认尚未决定的同住条件；已明确的拒绝不会重新询问。",
    ),
    F.RENTAL_MODE: ("你想整租一套，还是租房间？", "租住对象决定哪些房源值得比较。"),
    F.RENTAL_PRIVACY: (
        "你希望独享一间卧室，还是也接受与别人同住一间？",
        "独立房间、搭房和床位需要分开筛选。",
    ),
    F.LOCATION_AREA: (
        "你希望住在哪个区域，或靠近哪个学校、工作地点？也可以告诉我区域不限。",
        "先确定搜索范围，才能给你有用的建议。",
    ),
    F.BUDGET_MAX_MONTHLY_SGD: (
        "每月租金预算大约多少？是否需要包含水电网？",
        "用你实际考虑的费用范围比较，暂不需要强定最高价。",
    ),
    F.BEDROOMS_MINIMUM: ("你们至少需要几间卧室？", "先确认实际需要的居住空间。"),
    F.HOUSEHOLD_OCCUPANTS: ("预计几个人入住？", "入住人数会影响房源资格。"),
    F.MOVE_IN_DATE_RANGE: (
        "你最早和最晚希望什么时候入住？",
        "你提到入住较急，需要先核对能否按时入住。",
    ),
    F.LEASE_TERM: (
        "你打算住多久，租期是否可以商量？",
        "短期和长期的可选房源可能不同。",
    ),
    F.POLICY_COOKING: (
        "做饭是必须满足的要求，还是可以商量？",
        "这会决定是否保留限制做饭的候选。",
    ),
    F.FURNISHING: (
        "家具配置还没确定：需要全套、部分家具，还是可以不带家具？",
        "只确认尚未确定的家具条件，不改动其他已知要求。",
    ),
    F.POLICY_PETS: (
        "宠物条件仍有未明确的部分；你计划带哪些宠物一起入住？",
        "已提供的宠物原话会保留，许可仍需核对具体单位。",
    ),
    F.TRANSIT_MRT: (
        "关于地铁，你关心靠近哪个站，还是只是在询问周边噪音？",
        "不把噪音问句或步行接驳推断成具体通勤时间。",
    ),
    F.PRIORITY: (
        "如果价格、地点和居住条件不能同时满足，你最希望优先保留哪一点？",
        "当前候选有不同取舍，需要按你的重点比较。",
    ),
}
EN_QUESTIONS = {
    F.RENTAL_MODE: (
        "Would you like a whole unit or a room?",
        "This determines which homes are relevant.",
    ),
    F.RENTAL_PRIVACY: (
        "Do you need a private bedroom, or would you share a bedroom?",
        "Private rooms, shared rooms and bedspaces need separate screening.",
    ),
    F.LOCATION_AREA: (
        "Which area, school or workplace should we focus on? You can also say anywhere.",
        "This gives the search a useful scope.",
    ),
    F.BUDGET_MAX_MONTHLY_SGD: (
        "What monthly budget do you have in mind, and should it include utilities?",
        "We can start with a target rather than a strict ceiling.",
    ),
    F.BEDROOMS_MINIMUM: (
        "How many bedrooms do you need?",
        "This determines the space you require.",
    ),
    F.HOUSEHOLD_OCCUPANTS: (
        "How many people will move in?",
        "We need to check occupancy limits.",
    ),
    F.MOVE_IN_DATE_RANGE: (
        "What is your earliest and latest move-in date?",
        "You mentioned an urgent move.",
    ),
    F.POLICY_COOKING: (
        "Is cooking essential or negotiable?",
        "This affects which restrictions are acceptable.",
    ),
    F.PRIORITY: (
        "Which matters most if price, location and comfort conflict?",
        "The available homes involve different trade-offs.",
    ),
}


def english(message):
    return bool(message.strip()) and not re.search(r"[\u4e00-\u9fff]", message)


LABELS = {f: q[0] for f, q in QUESTIONS.items()}


def consultation_options(
    state: PreferenceState, *, message: str, recent_messages=()
) -> ConsultationOptions:
    values = {v.field: v for v in state.values}
    acks = {a.field: a.status for a in state.consultation.acknowledgements}
    flexible = {f for f, status in acks.items() if status == "flexible"}
    declined = {f for f, status in acks.items() if status == "declined"}
    for fields in (flexible, declined):
        if fields & {F.COOKING_REQUIRED, F.POLICY_COOKING}:
            fields.update((F.COOKING_REQUIRED, F.POLICY_COOKING))
    locations = {F.LOCATION_AREA, F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}
    questions = []
    blockers = []

    def require(field, question=None, reason=None):
        if field in blockers or (
            field in flexible
            and not any(p.field == field for p in state.pending_clarifications)
        ):
            return
        blockers.append(field)
        if field not in declined or any(
            p.field == field for p in state.pending_clarifications
        ):
            default = QUESTIONS.get(
                field,
                (
                    "这项要求存在歧义，请明确你最终希望保留的条件。",
                    "需要解决当前条件之间的冲突。",
                ),
            )
            questions.append(
                AdvisorQuestion(
                    field=field,
                    question=question or default[0],
                    reason=reason or default[1],
                )
            )

    for p in state.pending_clarifications:
        from api.domain.clarification_policy import assess_clarification
        if not assess_clarification(p, state).ask_user:
            blockers.append(p.field)  # Remains unqualified; never silently satisfied.
            continue
        # The model's raw reason is not allowed to introduce listing facts.
        require(
            p.field,
            QUESTIONS.get(p.field, ("这项要求存在歧义，请说明你最终希望采用的条件。",))[
                0
            ],
        )
    mode = values.get(F.RENTAL_MODE)
    if not mode and F.RENTAL_MODE not in flexible:
        require(F.RENTAL_MODE)
    if mode and mode.value == "shared" and F.RENTAL_PRIVACY not in values:
        require(F.RENTAL_PRIVACY)
    if not (locations & values.keys() or locations & flexible):
        require(F.LOCATION_AREA)
    if F.BUDGET_MAX_MONTHLY_SGD not in values:
        require(F.BUDGET_MAX_MONTHLY_SGD)
    if mode and mode.value == "whole_unit":
        if (
            state.profile.value == "family"
            or (
                F.HOUSEHOLD_OCCUPANTS in values
                and values[F.HOUSEHOLD_OCCUPANTS].value > 1
            )
        ) and F.BEDROOMS_MINIMUM not in values:
            require(F.BEDROOMS_MINIMUM)
        if state.profile.value == "family" and F.HOUSEHOLD_OCCUPANTS not in values:
            require(F.HOUSEHOLD_OCCUPANTS)
    context = (
        " ".join(
            m.get("content", "") for m in recent_messages if m.get("role") == "user"
        )
        + " "
        + message
    )
    if (
        re.search(r"急着|急需|尽快入住|马上入住|urgent|asap", context, re.IGNORECASE)
        and F.MOVE_IN_DATE_RANGE not in values
    ):
        require(F.MOVE_IN_DATE_RANGE)
    if re.search(
        r"(?:WFH|居家办公|在家工作).*(?:做饭|煮饭|cook)", context, re.IGNORECASE
    ) and not ({F.POLICY_COOKING, F.COOKING_REQUIRED} & values.keys()):
        require(F.POLICY_COOKING)
    preview = bool(
        re.search(
            r"(?:先|直接|立即).{0,5}(?:给我看|看几|看看|看房|看(?:初步)?候选|推荐)|(?:show|browse).{0,15}(?:first|now)|just show",
            message,
            re.IGNORECASE,
        )
    )
    if english(message):
        questions = [
            q.model_copy(
                update={
                    "question": EN_QUESTIONS.get(
                        q.field,
                        (
                            "Could you clarify this conflicting requirement?",
                            "This affects the search.",
                        ),
                    )[0],
                    "reason": EN_QUESTIONS.get(
                        q.field, ("", "This affects the search.")
                    )[1],
                }
            )
            for q in questions
        ]
    # An undecided area is still a blocker, not permission to search everywhere
    # or a reason to ask for a workplace the user has declined to share.
    undecided_area = re.search(
        r"(?:地点|区域|地区).{0,6}(?:还没决定|没想好|不确定)|(?:还没决定|没想好).{0,6}(?:住哪|区域)|(?:area|location).{0,15}(?:undecided|not decided)",
        context,
        re.IGNORECASE,
    )
    if undecided_area and not any(
        p.field == F.LOCATION_AREA for p in state.pending_clarifications
    ):
        questions = [q for q in questions if q.field != F.LOCATION_AREA]
    if F.DESTINATION_WORKPLACE in declined:
        questions = [
            q.model_copy(
                update={
                    "question": (
                        "Which residential area would you prefer? You can also say any area is acceptable."
                        if english(message)
                        else "你对居住区域有什么偏好？如果确实都能接受，也可以告诉我区域不限。"
                    )
                }
            )
            if q.field == F.LOCATION_AREA
            else q
            for q in questions
        ]
    return ConsultationOptions(
        can_query_inventory=bool(values or flexible),
        can_recommend=not blockers,
        preview_requested=preview,
        blockers=tuple(blockers),
        questions=tuple(questions),
        declined=tuple(declined),
    )


def requirement_summary(state: PreferenceState, *, message="") -> str:
    labels = {
        F.BUDGET_TARGET_MONTHLY_SGD: "理想月租",
        F.HOUSEHOLD_PETS: "随住宠物（单位许可待核实）",
        F.BUDGET_MAX_MONTHLY_SGD: "月租预算",
        F.LOCATION_AREA: "区域",
        F.DESTINATION_SCHOOL: "学校",
        F.DESTINATION_WORKPLACE: "工作地点",
        F.DESTINATION_FREQUENT: "常去地点",
        F.COMMUTE_FREQUENCY: "出行频率",
        F.HOUSEHOLD_OCCUPANTS: "入住人数",
        F.BEDROOMS_MINIMUM: "至少卧室数",
        F.BEDROOMS_PREFERRED: "加分卧室数",
        F.COMMUTE_MAX_MINUTES: "通勤",
        F.LEASE_TERM: "租期",
        F.FURNISHING: "家具",
        F.MOVE_IN_DATE_RANGE: "入住时间",
        F.RENTAL_MODE: "租住方式",
        F.RENTAL_PRIVACY: "房间要求",
        F.PRIORITY: "优先考虑",
        F.PROPERTY_TYPE: "房产类型",
        F.POLICY_COOKING: "做饭",
        F.POLICY_PETS: "宠物",
        F.POLICY_VISITORS: "访客",
        F.LANDLORD_RESIDENT_ACCEPTED: "接受屋主同住",
        F.PRIVATE_BATHROOM_REQUIRED: "必须独立卫生间",
        F.COOKING_REQUIRED: "必须允许做饭",
        F.UTILITIES_INCLUDED_REQUIRED: "包含水电",
        F.TWO_OCCUPANTS_REQUIRED: "必须允许双人入住",
        F.TWO_OCCUPANT_BUDGET: "双人总月租上限",
        F.COMMUTE_MODE: "通勤方式",
        F.COMMUTE_TIME_SEMANTICS: "通勤时间语义",
        F.COMMUTE_TIME_WINDOW: "通勤时间范围",
        F.COMMUTE_RECURRING_SCHEDULE: "固定通勤时刻",
    }
    enums = {
        "whole_unit": "整租",
        "shared": "租房间",
        "any": "不限",
        "private_room": "独享卧室",
        "shared_room": "搭房",
        "bedspace": "床位",
        "public_transport": "公共交通",
        "walk": "步行",
        "drive": "开车",
        "cycle": "骑行",
        "price": "价格",
        "commute": "通勤",
        "comfort": "居住条件",
        "flexible": "可商量",
    }
    is_english = english(message)
    if is_english:
        labels.update(
            {
                F.BUDGET_MAX_MONTHLY_SGD: "Monthly budget",
                F.BUDGET_TARGET_MONTHLY_SGD: "Ideal rent (not a cap)",
                F.HOUSEHOLD_PETS: "Pets moving in (permission unverified)",
                F.LOCATION_AREA: "Area",
                F.DESTINATION_SCHOOL: "School",
                F.DESTINATION_WORKPLACE: "Workplace",
                F.DESTINATION_FREQUENT: "Frequent destination",
                F.COMMUTE_FREQUENCY: "Visit frequency",
                F.HOUSEHOLD_OCCUPANTS: "People",
                F.BEDROOMS_MINIMUM: "Bedrooms",
                F.COMMUTE_MAX_MINUTES: "Commute",
                F.COMMUTE_MODE: "Transport",
                F.LEASE_TERM: "Lease",
                F.FURNISHING: "Furnishing",
                F.MOVE_IN_DATE_RANGE: "Move-in",
                F.RENTAL_MODE: "Rental",
                F.RENTAL_PRIVACY: "Room",
                F.PRIORITY: "Priority",
                F.POLICY_COOKING: "Cooking",
                F.POLICY_PETS: "Pets",
                F.POLICY_VISITORS: "Visitors",
            }
        )
        enums = {
            "whole_unit": "whole unit",
            "shared": "room",
            "private_room": "private bedroom",
            "shared_room": "shared bedroom",
            "bedspace": "bedspace",
            "public_transport": "public transport",
            "walk": "walking",
            "drive": "driving",
            "cycle": "cycling",
            "any": "any",
            "price": "price",
            "commute": "commute",
            "comfort": "comfort",
            "flexible": "flexible",
        }
    parts = []
    for v in state.values:
        if v.field == F.BUDGET_MAX_MONTHLY_SGD and linked_total_budgets(state):
            continue
        if v.field == F.PRIORITY and any(
            item.importance_source_message_id
            for item in state.values
            if item.field == F.BUDGET_MAX_MONTHLY_SGD
        ):
            continue
        if v.field not in labels:
            continue
        value = enums.get(str(v.value), str(v.value))
        if isinstance(v.value, bool):
            value = (
                ("yes" if v.value else "no")
                if is_english
                else ("是" if v.value else "否")
            )
            display = boolean_preference_display(v.field, v.value, v.strength, english=is_english)
            if display:
                labels[v.field], value = display
        if v.field == F.PROPERTY_TYPE:
            aliases = {
                "hdb_block": "HDB",
                "condominium": "Condo",
                "landed": "Landed",
                "apartment": "Apartment",
                "any": "不限",
            }
            value = " / ".join(
                aliases.get(t, t)
                for t in (v.value if isinstance(v.value, list) else [v.value])
            )
        if v.field == F.BUDGET_TARGET_MONTHLY_SGD:
            value = f"S${v.value:g}" + (" target, not a ceiling" if is_english else "左右（理想目标）")
        elif v.field == F.BUDGET_MAX_MONTHLY_SGD:
            value = f"S${v.value:g}" + (
                "左右" if v.strength.value == "soft" else "以内"
            )
        elif v.field == F.COMMUTE_MAX_MINUTES:
            value = (
                "期望约" if v.strength.value == "soft" else "最多"
            ) + f"{v.value:g}分钟（路线待核实）"
        elif v.field == F.MOVE_IN_DATE_RANGE:
            value = "至".join(dict.fromkeys(x for x in v.value.values() if x))
        elif v.field == F.TWO_OCCUPANT_BUDGET:
            labels[v.field] = "Total monthly budget for two" if is_english else "双人总预算"
            value = ("around " if v.strength.value == "soft" else "up to ") + f"S${v.value:g}" if is_english else f"S${v.value:g}" + ("左右（可商量）" if v.strength.value == "soft" else "以内")
        if is_english and v.field == F.BUDGET_MAX_MONTHLY_SGD:
            value = (
                "around " if v.strength.value == "soft" else "up to "
            ) + f"S${v.value:g}"
        elif is_english and v.field == F.COMMUTE_MAX_MINUTES:
            value = (
                "ideally " if v.strength.value == "soft" else "at most "
            ) + f"{v.value:g} minutes (route unverified)"
        if v.importance_source_message_id:
            priority_label = {
                "primary": "top priority" if is_english else "最重要",
                "important": "important" if is_english else "重要",
                "nice_to_have": "nice to have" if is_english else "有更好",
            }[v.importance.value]
            value += f"（{priority_label}）"
        parts.append(f"{labels[v.field]}: {value}")
    for ack in state.consultation.acknowledgements:
        if ack.field not in labels or any(v.field == ack.field for v in state.values):
            continue
        status = (
            (
                "flexible / unrestricted"
                if ack.status == "flexible"
                else "not shared yet"
            )
            if is_english
            else ("不限 / 可灵活安排" if ack.status == "flexible" else "暂不提供")
        )
        parts.append(f"{labels[ack.field]}: {status}")
    if is_english:
        return (
            "Noted: " + "; ".join(parts) + "."
            if parts
            else "Let's identify what matters for your home."
        )
    return (
        "已记下：" + "；".join(parts) + "。"
        if parts
        else "我们先确定对你最重要的居住要求。"
    )
