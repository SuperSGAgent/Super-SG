"""Rental model wire guidance, validation telemetry and visible fallback status."""

import json
import logging
import re
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
)

from api.domain.consultation_context import model_preference_context
from api.domain.preference_reconciliation import reconcile_patch
from api.domain.preferences import (
    ROOM_BOOLEAN_FIELDS,
    PreferenceClarification,
    PreferenceField,
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
    RentalProfile,
    apply_preference_patch,
    explicit_strength,
    requirement_clause,
)
from api.domain.rental_advisor import AdvisorProposal
from api.domain.requirement_semantics import relative_calendar_month, singapore_today
from api.services.rental_fallback import (
    destination_reference_only,
    evidence_only_preference_fallback,
)

logger = logging.getLogger(__name__)
ExtractionStatus = Literal["model", "rules", "unparsed", "control"]


class RentalPatchModelOutput(BaseModel):
    _wire_issues: tuple[dict[str, str], ...] = PrivateAttr(default=())
    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=4000)
    profile: RentalProfile | None = None
    patch: PreferencePatch
    ready: bool = False
    advisor: AdvisorProposal | None = None

    @field_validator("advisor", mode="wrap")
    @classmethod
    def preserve_patch_on_advisor_error(cls, value, handler):
        try:
            return handler(value)
        except ValidationError:
            # An optional wording/action proposal must not invalidate a grounded
            # preference patch. Never log its free-form contents.
            rejected = AdvisorProposal(action="advise", advice="defer")
            rejected._validation_failed = True
            logger.warning("rental_advisor_failed code=INVALID_PROPOSAL path=advisor")
            return rejected


def preference_model_context(
    state: PreferenceState, message_id: str, *, compact=False
) -> str:
    from api.services.rental_wire import CompactRentalOutput

    schema = json.dumps(
        (
            CompactRentalOutput if compact else RentalPatchModelOutput
        ).model_json_schema(),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (
        f"当前日期：{singapore_today().isoformat()}。\n"
        f"当前需求读视图（无内部候选标识）：{json.dumps(model_preference_context(state),ensure_ascii=False)}\n"
        f"当前 preference revision：{state.revision}。\n"
        f"当前消息 ID：{message_id}。\n"
        "比较中的次要项不是硬要求：安静比靠近地铁重要不等于必须靠近地铁。公共交通可坐地铁或巴士是同一交通方式族，不是分钟数歧义。"
        "用户说不用强求/不再要求独卫，使用private_bathroom.required=false或remove，保留其他条件。没有宠物是租客事实，不得输出policy.pets=no限制房源。"
        "明年/今年/后年按给定新加坡当前日期解析；明确整月可用当月首末日，模糊月初中旬月底不可编造边界。安静、夜班、禁烟等无法筛选的诉求保留原话待核实，不阻断已有条件的初步找房。"
        "只提取最后一条用户消息支持的 patch；历史消息仅供理解，不能复制历史 evidence。"
        "source_message_id 原样使用当前消息 ID，base_revision 原样使用当前 revision。"
        "本轮明确说‘一家三口’就是 family，并提取 household.occupants=3；‘整租两房’对应 whole_unit 和 bedrooms.minimum=2。这些只是映射示例，原文没有的条件绝不能添加。"
        "本轮未说明身份则 profile=null，即使历史提到家庭，也不要重新输出 family。"
        "每个 set 的 value 必须满足其 field 对应 JSON 类型，不能用数字字符串、对象或数组替代。"
        "已知地点/预算时，地点最重要、价格其次表示对应原值的importance=primary/important，不是全局priority歧义，不得写成不限或改为软上限。家具最好有表示furnishing=有家具且strength=soft，不等于必须全套家具。"
        "priority只能price/comfort/commute/flexible；绝不能用价格、low_price等其他值。lease.term保留当前原话时长，不翻译成12个月。独立房间/独享卧室/private room同时表示rental_mode=shared和rental.privacy=private_room。只改变importance时保留原有值及软硬强度；排序重要不等于改预算为软条件。"
        "location.area 只用于居住区域；NUS/NTU等学校及其附近只用destination.school，不得同时写成location.area。工作目的地同理。household.occupants/bedrooms.minimum 使用整数。"
        "地点/学校/工作地点：最好/优先/尽量/prefer/ideally 表示 soft；必须/只能/must/only 表示 hard，矛盾则 clarification。evidence_text 包含强度措辞。"
        "家具保留明确原话：家具齐全/全套家具/全配家具；部分家具/半配家具；无家具/没有家具/不带家具；有家具/带家具可接受部分或全家具。"
        "家具一般、不要没有家具、不一定要家具等未知或否定表达必须 clarification；明确取消家具要求使用 remove，不能猜成 unfurnished。"
        "MRT/通勤要求必须保留为 transit.mrt / commute.max_minutes，缺证据不等于取消用户要求或已验证满足。"
        "所有字段均保留原话的软硬强度；最好/希望/尽量通勤30分钟或半小时是 commute.max_minutes=30、strength=soft，绝不能因为字段名含 max 就改为 hard。"
        "租一个房间/租一间房/普通房/主人房/rent a room 对应 rental_mode=shared，不代表整套房卧室数。"
        "租期一年/租一年/lease for one year 必须保存 lease.term 的原文时长，租期不等于入住日期。"
        "屋主同住接受与否用 landlord_resident.accepted 布尔值；不接受为false，接受true不代表必须有屋主。"
        "不想跟房东一起住是明确false，不是歧义。地点不一定在某处且以通勤为准是居住范围flexible，不能从工作地名中截取north等区域。one-north等名称必须完整保留。"
        "同一双人总预算同时输出普通预算和双人预算时，值和strength必须一致；不同计费口径须有各自明确证据。频率 commute.frequency 使用例如3/week或1/day的标准值，evidence_text保留原话，不添加未说明的频率。"
        "入住中旬/上旬/下旬等模糊日期先保留原话待核实，不能发明具体日期边界；主人房名称保留为待核实房型诉求，不声称独享卧室就满足了主人房。"
        "clarifications仅用于用户实际提到但含义有冲突的条件，不用于补齐所有未知字段。工作目的地/通勤时限已明确时，不得用该句伪造transit.mrt歧义或强迫用户选择站点、交通方式、步行距离。"
        "水电网包或不包都可以、with or without utilities均表示utilities_included.required=false，不是true，也不需要追问。"
        "独立卫生间、做饭、包含水电、双人入住分别用 private_bathroom.required / cooking.required / utilities_included.required / two_occupants.required 布尔值。"
        "可没有独立卫生间表示 private_bathroom.required=false，不是房屋没有卫生间，也不是禁止独卫。"
        "双人总月租上限用 budget.two_occupants_max_monthly_sgd；不从最大入住人数推断双人政策或租金。"
        "importance 与 strength 独立：明确最重要为primary，有更好/可有可无为nice_to_have；未表达重要性时省略importance，不猜测。"
        "commute.mode=public_transport/walk/drive/cycle；commute.time_semantics=depart_at/arrive_by。时间未提供时不生成默认通勤时刻。"
        "逐项检查本轮的预算、通勤、租住模式、租期及其他明确要求，不要遗漏多条件句子里的后半句。范围、否定、冲突只澄清相关字段，其他明确字段照常提取。"
        "rental_mode 只能 whole_unit/shared/any，property.type 不能代替卧室数；HDB 或 Condo 都可以时 property.type=[hdb_block,condominium]，不能扩大成 any。"
        "预算‘左右/约/around’表示 soft；明确上限/最多/不超过才是 hard。不要把 soft 擅自改成 hard。"
        "日期使用 earliest/latest，至少一个明确日期边界；有歧义才 clarification。"
        "字段缺失保留已有值，不要重复追问已确认的信息。reply 简短，把输出空间留给完整 patch。"
        "询问房源事实（例如广告月租包括水电吗、是否允许宠物）不代表用户要求必须包含水电或必须允许宠物；随住宠物用household.pets=cat/dog/cat,dog/none，原话证明带宠物时应同时用policy.pets表达需要接纳这些宠物；这是用户需求，不是房源已许可。不得重复询问已明确的宠物种类。理想月租用budget.target_monthly_sgd且soft，硬上限另用budget.max_monthly_sgd；两者不可合并或互相覆盖。"
        "household.occupants只在原话明确人数、家庭几口、情侣夫妻或独自入住时输出；我、孩子、宠物不构成具体人数证据。"
        "每个字段每轮最多一个operation：多个区域或MRT站点保留在同一个原话字符串，不能拆成同字段多个操作。"
        "schema未支持的浴室数量、犬体型、噪音和否定户型等细节由原始用户上下文保留待核实，不能发明字段，也不能改写成独立卫生间要求。每个q使用最短充分原话，避免整段重复。"
        "rental.privacy 仅在明确独享卧室/独立房间时为 private_room，搭房为 shared_room，床位为 bedspace；泛称租一个房间不能推断隐私。"
        "预算/区域/入住等明确不限或灵活，用 patch.acknowledgements=[{field,status:flexible,source_message_id,evidence_text}]；暂不回答为 declined，未决定不是 flexible；入住灵活不生成虚构的日期范围。"
        "已有具体条件要取消时同时给有依据的 remove；从整租改成单间时明确处理旧 bedrooms.minimum，不能沿用整套卧室数。"
        "advisor 可提出 ask/confirm/advise/recommend/preview/no_suitable_candidates，question_fields 最多一个关键未知字段；candidate_ids 留空。已知、不限、拒答字段不重复问；这只是提案，后端会按实际库存复核。"
        "不得声称已找到房源或编造候选数量、价格、通勤和匹配结论。"
        + (
            "\n使用紧凑协议：顶层base_revision/operations/clarifications/acknowledgements/reply/profile/ready/及简短advisor；不要patch包装或source_message_id。先给advisor提案：用户问具体房源事实时为{action:advise,advice:evidence_gap}；追问时给一个未知question_fields。不输出事实性自由文本或candidate_ids。每个operation用f=field、v=value、s=strength、q=当前消息原话；o省略即set，remove必须o=remove且不带v/s/i。i只在明确重要性时提供。clarifications和acknowledgements使用f/q，其余字段见schema。消息ID和schema_version由后端填入；不要重复输出。reply尽量省略或极短，把空间留给全部条件。"
            if compact
            else ""
        )
        + f"\n必须满足的完整 JSON Schema：{schema}"
    )


def record_extraction_failure(code: str, issues: tuple[dict[str, str], ...]) -> None:
    # Callers provide only static codes/schema-derived paths. Never pass an
    # exception object, raw provider text, message/evidence or model credentials.
    logger.warning(
        "rental_extraction_failed code=%s issues=%s", code, json.dumps(issues)
    )


def recover_model_preferences(
    output: RentalPatchModelOutput,
    *,
    state: PreferenceState,
    message: str,
    client_message_id: str,
) -> tuple[RentalPatchModelOutput, tuple[dict[str, str], ...]]:
    """Prepare one atomic patch; independently revalidate every retained field.

    No model retries or persistence. Invalid global revision fences reject the
    entire proposal. Literal supplementation never borrows prior-turn evidence.
    """
    fallback = evidence_only_preference_fallback(
        message=message, client_message_id=client_message_id, state=state
    )
    issues: list[dict[str, str]] = list(output._wire_issues)

    def validate(patch, profile=None):
        return apply_preference_patch(
            state,
            patch,
            client_message_id=client_message_id,
            user_message=message,
            proposed_profile=profile,
        )

    def single(**kwargs):
        return PreferencePatch(base_revision=state.revision, **kwargs)

    if output.patch.base_revision != state.revision:
        return RentalPatchModelOutput(
            reply=fallback.reply,
            profile=fallback.profile,
            patch=fallback.patch,
            ready=fallback.ready,
        ), ({"path": "patch.base_revision", "reason": "stale_revision"},)

    literal = {op.field: op for op in fallback.patch.operations}
    literal_pending = {item.field: item for item in fallback.patch.clarifications}
    def property_question(field, quote):
        from api.domain.requirement_semantics import is_property_query
        clause = requirement_clause(message, quote)
        return field in {*ROOM_BOOLEAN_FIELDS, PreferenceField.POLICY_PETS, PreferenceField.POLICY_COOKING, PreferenceField.POLICY_VISITORS, PreferenceField.AMENITIES} and is_property_query(clause, message) and not re.search(r"必须|我要求|我需要|一定要|\b(?:must|require|need)\b", clause, re.IGNORECASE)

    accepted = {}
    pending = {}
    blocked_replacements = set()
    for index, op in enumerate(output.patch.operations):
        from api.domain.requirement_semantics import private_bedroom_not_unit_size
        if op.field == PreferenceField.BEDROOMS_MINIMUM and private_bedroom_not_unit_size(requirement_clause(message, op.evidence_text)):
            issues.append({'path': f'patch.operations.{index}', 'field': op.field.value, 'reason': 'private_bedroom_not_unit_size'})
            continue
        if op.op == "set" and op.field == PreferenceField.DESTINATION_FREQUENT:
            from api.domain.requirement_semantics import affirmed_residential_reference
            if affirmed_residential_reference(message, str(op.value)):
                op = op.model_copy(update={"field": PreferenceField.LOCATION_AREA})
                issues.append({"path": f"patch.operations.{index}", "reason": "residential_role_normalized", "field": op.field.value})
        if op.op == "set" and op.field == PreferenceField.COMMUTE_FREQUENCY:
            from api.domain.requirement_semantics import normalized_frequency
            canonical = normalized_frequency(str(op.value))
            if canonical:
                op = op.model_copy(update={"value": canonical})
        from api.domain.requirement_semantics import is_place_location_query
        if op.field in {PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_WORKPLACE,
                        PreferenceField.DESTINATION_FREQUENT, PreferenceField.LOCATION_AREA} and is_place_location_query(requirement_clause(message, op.evidence_text)):
            issues.append({'path': f'patch.operations.{index}', 'field': op.field.value,
                           'reason': 'place_question_not_preference'})
            continue
        if property_question(op.field, op.evidence_text):
            issues.append({'path': f'patch.operations.{index}', 'field': op.field.value,
                           'reason': 'property_question_not_preference'})
            continue
        if (op.op == "set" and op.field == PreferenceField.LOCATION_AREA
                and destination_reference_only(state, message, str(op.value))):
            issues.append({"path": f"patch.operations.{index}", "field": op.field.value,
                           "reason": "destination_reference_not_residence"})
            continue
        # School-only phrases denote a destination anchor, never a residential
        # boundary. Normalize only this closed literal case; preserve real areas.
        if op.op == "set" and op.field == PreferenceField.LOCATION_AREA:
            school_only = re.fullmatch(
                r"\s*(NUS|NTU|SMU|SUTD|SIT|SUSS)\s*(?:附近|周边|nearby)?\s*",
                str(op.value),
                re.IGNORECASE,
            )
            if school_only and PreferenceField.DESTINATION_SCHOOL in literal:
                op = literal[PreferenceField.DESTINATION_SCHOOL]
        try:
            validate(single(operations=(op,)))
            accepted[op.field] = op
            if (
                op.field
                in {
                    PreferenceField.RENTAL_MODE,
                    PreferenceField.HOUSEHOLD_OCCUPANTS,
                    PreferenceField.BEDROOMS_MINIMUM,
                    PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                    PreferenceField.TWO_OCCUPANT_BUDGET,
                }
                and op.op == "set"
            ):
                if op.field in literal_pending and op.field != PreferenceField.BEDROOMS_MINIMUM:
                    accepted.pop(op.field)
                    pending[op.field] = literal_pending[op.field]
                    issues.append(
                        {
                            "path": f"patch.operations.{index}.value",
                            "field": op.field.value,
                            "reason": "ambiguous_rental_mode"
                            if op.field == PreferenceField.RENTAL_MODE
                            else "ambiguous_literal_value",
                        }
                    )
                elif op.field in literal and op.value != literal[op.field].value and op.field not in {PreferenceField.BEDROOMS_MINIMUM, PreferenceField.HOUSEHOLD_OCCUPANTS}:
                    accepted[op.field] = literal[op.field]
                    issues.append(
                        {
                            "path": f"patch.operations.{index}.value",
                            "field": op.field.value,
                            "reason": "rental_mode_value_mismatch"
                            if op.field == PreferenceField.RENTAL_MODE
                            else "literal_value_mismatch",
                        }
                    )
                elif (
                    op.field in {PreferenceField.BUDGET_MAX_MONTHLY_SGD, PreferenceField.TWO_OCCUPANT_BUDGET}
                    and op.field in literal
                    and op.strength != literal[op.field].strength
                ):
                    accepted[op.field] = literal[op.field]
                    issues.append({
                        "path": f"patch.operations.{index}.strength",
                        "field": op.field.value,
                        "reason": "literal_strength_mismatch",
                    })
        except PreferencePatchError as exc:
            issue = {**exc.issue, "field": op.field.value}
            issue["path"] = issue["path"].replace(
                "operations.0.", f"operations.{index}."
            )
            issues.append(issue)
            replacement = literal.get(op.field)
            if exc.issue["reason"] == "relative_calendar_mismatch":
                expected = relative_calendar_month(requirement_clause(message, op.evidence_text))
                replacement = op.model_copy(update={"value": expected})
            # Never turn a removal/false proposal into an asserted requirement
            # merely because the fallback lacks the vocabulary to understand it.
            if replacement is not None and (op.op == "remove" and replacement.op == "set"
                    or op.field in ROOM_BOOLEAN_FIELDS and op.value is False and replacement.value is True
                    and not (op.strength == replacement.strength == "soft")) :
                blocked_replacements.add(op.field)
                replacement = None
            if (
                replacement is None
                and exc.issue["reason"] == "explicit_strength_mismatch"
            ):
                strength, conflict = explicit_strength(
                    requirement_clause(message, op.evidence_text),
                    approximate=op.field == PreferenceField.COMMUTE_MAX_MINUTES,
                )
                if strength is not None and not conflict:
                    replacement = op.model_copy(update={"strength": strength})
            if replacement is not None:
                try:
                    validate(single(operations=(replacement,)))
                except PreferencePatchError as repair_error:
                    issues.append(
                        {
                            **repair_error.issue,
                            "field": op.field.value,
                            "path": repair_error.issue["path"].replace(
                                "operations.0.", f"operations.{index}."
                            ),
                        }
                    )
                else:
                    accepted[op.field] = replacement
            if op.field not in accepted and exc.issue["reason"] not in {
                "ungrounded_evidence",
                "wrong_message_id",
                "ungrounded_household_count",
                "ungrounded_duration",
                "ungrounded_frequent_destination",
                "access_leg_not_commute_mode",
                "ungrounded_commute_mode",
                "destination_reference_not_residence",
                "unconfirmed_date_boundaries",
                "station_reference_not_requirement",
                "tenant_fact_not_property_requirement",
            }:
                pending[op.field] = PreferenceClarification(
                    field=op.field,
                    source_message_id=client_message_id,
                    evidence_text=op.evidence_text,
                    reason="这项要求存在冲突或含义不明确，请确认这一个条件。",
                )

    for index, item in enumerate(output.patch.clarifications):
        if property_question(item.field, item.evidence_text):
            issues.append({'path': f'patch.clarifications.{index}', 'field': item.field.value,
                           'reason': 'property_question_not_preference'})
            continue
        try:
            validate(single(clarifications=(item,)))
        except PreferencePatchError as exc:
            issues.append(
                {
                    **exc.issue,
                    "field": item.field.value,
                    "path": exc.issue["path"].replace(
                        "clarifications.0.", f"clarifications.{index}."
                    ),
                }
            )
            continue
        if item.field in literal:
            accepted[item.field] = literal[item.field]
            issues.append(
                {
                    "path": f"patch.clarifications.{index}",
                    "field": item.field.value,
                    "reason": "resolved_explicit_literal",
                }
            )
        else:
            pending[item.field] = item

    for field, op in literal.items():
        if field in blocked_replacements:
            continue
        if (
            op.importance is not None
            and field in accepted
            and accepted[field].importance is None
        ):
            accepted[field] = op
            issues.append(
                {
                    "path": "patch.operations",
                    "field": field.value,
                    "reason": "omitted_explicit_importance",
                }
            )
        if field not in accepted and field not in pending:
            prior = next((item for item in state.values if item.field == field), None)
            if (op.op == "set" and prior is not None and prior.value == op.value
                    and prior.strength == op.strength
                    and (op.importance is None or prior.importance == op.importance)
                    and not any(item.field == field for item in state.pending_clarifications)):
                continue
            accepted[field] = op
            issues.append(
                {
                    "path": "patch.operations",
                    "field": field.value,
                    "reason": "omitted_explicit_literal",
                }
            )
    ordered_importance = [
        op.importance for op in literal.values() if op.importance is not None
    ]
    if len(set(ordered_importance)) > 1 and len(ordered_importance) > 1:
        pending.pop(PreferenceField.PRIORITY, None)
    for item in fallback.patch.clarifications:
        if item.field not in accepted and item.field not in pending:
            pending[item.field] = item
            issues.append(
                {
                    "path": "patch.clarifications",
                    "field": item.field.value,
                    "reason": "unresolved_literal",
                }
            )

    profile = output.profile
    try:
        validate(single(), profile)
    except PreferencePatchError as exc:
        issues.append(exc.issue)
        profile = fallback.profile
    if profile is None and fallback.profile is not None:
        profile = fallback.profile
        issues.append({"path": "profile", "reason": "omitted_explicit_literal"})
    acknowledgements = {}
    for ack in (*fallback.patch.acknowledgements, *output.patch.acknowledgements):
        try:
            validate(
                single(operations=tuple(accepted.values()), acknowledgements=(ack,))
            )
        except PreferencePatchError as exc:
            issues.append(exc.issue)
        else:
            acknowledgements[ack.field] = ack
            pending.pop(ack.field, None)
    # A rejected operation may have generated a provisional clarification.
    # Recheck its topic too; a date rejected as a lease is not a lease ambiguity.
    for field, item in tuple(pending.items()):
        if field in accepted:
            pending.pop(field)
            continue
        try:
            # Topic validity depends on the accepted current-turn facts too.
            # Validating against old state alone can admit a redundant blocker
            # and then fail the final atomic patch after those facts are applied.
            validate(single(operations=tuple(accepted.values()), clarifications=(item,)))
        except PreferencePatchError as exc:
            pending.pop(field)
            issues.append({**exc.issue, "field": field.value})
    patch = reconcile_patch(
        base_revision=state.revision,
        operations=tuple(accepted.values()),
        clarifications=tuple(pending.values()),
        acknowledgements=tuple(acknowledgements.values()),
    )
    validate(patch, profile)
    if not issues:
        return output.model_copy(update={"patch": patch}), ()
    return RentalPatchModelOutput(
        reply=fallback.reply,
        profile=profile,
        patch=patch,
        ready=fallback.ready,
        advisor=output.advisor,
    ), tuple(issues)


def extraction_reply(reply: str, status: ExtractionStatus, message: str) -> str:
    # Recovery is observable through typed status and audit events. It is not
    # itself evidence that every renter statement needs repeating.
    return reply


def explicit_preview_control(
    message: str, revision: int
) -> RentalPatchModelOutput | None:
    """Closed conversation command, never a preference source or model claim."""
    import re

    if not re.fullmatch(
        r"\s*(?:先看初步候选|先给我看几套|先看看候选|先看候选|show options first|just show options)[。.!！]*\s*",
        message,
        flags=re.IGNORECASE,
    ):
        return None
    return RentalPatchModelOutput(
        reply="已保留现有条件，按你的明确要求展示初步候选；未核实条件不会被说成已满足。",
        patch=PreferencePatch(base_revision=revision),
    )
