from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.advisor_facts import preference_facts
from api.domain.preference_display import boolean_preference_display
from api.domain.preferences import (
    CommuteTimeWindow,
    DateRange,
    PreferenceClarification,
    PreferenceField,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    PreferenceValue,
    RentalProfile,
    apply_preference_patch,
    empty_preference_state,
    linked_total_budgets,
)
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.rental_extraction import ExtractionStatus, extraction_reply


class RentalPreferenceNotFoundError(LookupError):
    pass


class RentalPreferenceRevisionConflictError(RuntimeError):
    pass


class RentalMessageIdConflictError(RuntimeError):
    pass


class RentalPreferenceValidationError(ValueError):
    pass


@dataclass(frozen=True)
class PreparedPreferenceTurn:
    state: PreferenceState
    request_hash: str
    recent_messages: tuple[dict[str, str], ...]
    replay_response: dict[str, Any] | None = None


@dataclass(frozen=True)
class ConsultationDecision:
    ready: bool
    reply: str | None
    missing_fields: tuple[PreferenceField, ...] = ()


_LOCATION_FIELDS = {
    PreferenceField.LOCATION_AREA,
    PreferenceField.DESTINATION_SCHOOL,
    PreferenceField.DESTINATION_WORKPLACE,
    PreferenceField.DESTINATION_FREQUENT,
}
_IMMEDIATE_SEARCH = re.compile(
    r"(?:直接|立即|马上|先).{0,6}(?:推荐|给我看|看看|看房源|出结果)|"
    r"随便.{0,6}(?:推荐|看看)|"
    r"^\s*(?:都可以|都行|随便|没有要求|无所谓)[。！!]?\s*$|"
    r"(?:show|recommend).{0,12}(?:now|anything)|just\s+(?:show|recommend)",
    re.IGNORECASE,
)
_CJK = re.compile(r"[\u3400-\u9fff]")


def request_hash(
    *, task_id: UUID, client_message_id: str, base_revision: int, message: str
) -> str:
    payload = json.dumps(
        {
            "task_id": str(task_id),
            "client_message_id": client_message_id,
            "base_revision": base_revision,
            "message": message,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RentalPreferenceService:
    def __init__(self, session: Session):
        self.session = session

    def prepare(
        self,
        *,
        user_id: str,
        task_id: UUID,
        client_message_id: str,
        base_revision: int,
        message: str,
    ) -> PreparedPreferenceTurn:
        task = self._owned_task(user_id, task_id)
        if task.task_type != "find_home":
            raise RentalPreferenceNotFoundError
        digest = request_hash(
            task_id=task_id,
            client_message_id=client_message_id,
            base_revision=base_revision,
            message=message,
        )
        replay = self._existing_turn(task_id, client_message_id)
        if replay:
            if replay.request_hash != digest:
                raise RentalMessageIdConflictError
            return PreparedPreferenceTurn(
                state=PreferenceState.model_validate(replay.preference_state),
                request_hash=digest,
                recent_messages=(),
                replay_response=dict(replay.response_payload),
            )
        state = self._state(task)
        if state.revision != base_revision:
            raise RentalPreferenceRevisionConflictError
        return PreparedPreferenceTurn(
            state=state, request_hash=digest,
            recent_messages=self.context_messages(user_id=user_id, task_id=task_id, message=message),
        )

    def context_messages(self, *, user_id: str, task_id: UUID, message: str = ""):
        task = self._owned_task(user_id, task_id)
        if task.task_type != "find_home":
            raise RentalPreferenceNotFoundError
        turns = self.session.scalars(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.task_id == task.id)
            .order_by(RentalPreferenceTurn.sequence.desc())
            .limit(6)
        ).all()
        from api.domain.consultation_context import CONTEXT_TOPIC_PATTERNS

        anchors = {}
        for pattern in CONTEXT_TOPIC_PATTERNS:
            # Retrieve only the latest owned user report per topic, not guessed
            # assistant replies. Current/recent corrections supersede anchors.
            if re.search(pattern, message, re.IGNORECASE) or any(
                re.search(pattern, turn.user_message, re.IGNORECASE) for turn in turns
            ):
                continue
            anchor = self.session.scalar(
                select(RentalPreferenceTurn)
                .where(RentalPreferenceTurn.task_id == task.id,
                       RentalPreferenceTurn.user_message.op('~*')(pattern))
                .order_by(RentalPreferenceTurn.sequence.desc()).limit(1)
            )
            if anchor is not None:
                anchors[anchor.sequence] = anchor
        recent: list[dict[str, str]] = []
        for anchor in sorted(anchors.values(), key=lambda turn: turn.sequence):
            recent.append({'role': 'user', 'content': anchor.user_message[:2000]})
        for turn in reversed(turns):
            recent.extend(
                (
                    {"role": "user", "content": turn.user_message},
                    {"role": "assistant", "content": turn.assistant_reply},
                )
            )
        return tuple(recent)

    def commit(
        self,
        *,
        user_id: str,
        task_id: UUID,
        client_message_id: str,
        base_revision: int,
        message: str,
        digest: str,
        patch: PreferencePatch,
        proposed_profile: RentalProfile | None,
        proposed_ready: bool,
        assistant_reply: str,
        model: str,
        release_id: UUID | None,
        fallback_used: bool,
        extraction_status: ExtractionStatus = "model",
        workflow_run_id: UUID | None = None,
        agent_managed: bool = False,
        recovered_source_id: str | None = None,
        reset_reduction=None,
        actor_context=None,
        owned_context=None,
    ) -> dict[str, Any]:
        task = self._owned_task(user_id, task_id, lock=True)
        existing = self._existing_turn(task_id, client_message_id)
        if existing:
            if existing.request_hash != digest:
                raise RentalMessageIdConflictError
            return {**dict(existing.response_payload), "replayed": True}
        state = self._state(task)
        if state.revision != base_revision or patch.base_revision != base_revision:
            raise RentalPreferenceRevisionConflictError
        evidence_messages, reference_dates = {}, {}
        if recovered_source_id:
            from zoneinfo import ZoneInfo

            from api.platform.continuation import validate_adoption
            from api.services.rental_continuation import pending_rental_input
            adopted = validate_adoption(pending_rental_input(self.session,task,state),
                source_id=recovered_source_id,confirmation=message.strip(),message=message,
                revision=state.revision,values=state.model_dump(mode="json")["values"],now=datetime.now(UTC))
            evidence_messages = {adopted.source_message_id:adopted.message}
            reference_dates = {adopted.source_message_id:adopted.reported_at.astimezone(ZoneInfo("Asia/Singapore")).date()}
        try:
            if actor_context is not None:
                from api.domain.renter_actor import validate_renter_actor_context
                latest = self.session.scalar(select(RentalPreferenceTurn).where(
                    RentalPreferenceTurn.task_id == task.id)
                    .order_by(RentalPreferenceTurn.sequence.desc()).limit(1))
                epoch = (latest.response_payload.get('conversation_agent', {}).get('context_epoch_start_turn', 0)
                    if latest is not None else 0)
                expected = {'owner_id': str(user_id), 'task_id': str(task_id),
                    'message_id': client_message_id, 'epoch': epoch}
                if owned_context != expected:
                    raise ValueError('RENTER_CONTEXT_OWNED_BINDING_REQUIRED')
                validate_renter_actor_context(actor_context, owned_context=expected, message=message)
            transition = apply_preference_patch(
                state,
                patch,
                client_message_id=client_message_id,
                user_message=message,
                proposed_profile=proposed_profile,
                accepted_at=datetime.now(UTC),
                strict_proposal=agent_managed,
                evidence_messages=evidence_messages, reference_dates=reference_dates,
                reset_reduction=reset_reduction,
                actor_context=actor_context, owned_context=owned_context,
            )
        except ValueError as exc:
            raise RentalPreferenceValidationError(str(exc)) from exc
        next_state = transition.state
        task.preference_state = next_state.model_dump(mode="json")
        task.preference_revision = next_state.revision
        task.preference_updated_at = datetime.now(UTC)
        task.conversation_turn_sequence += 1
        task.last_activity_at = datetime.now(UTC)
        constraints = project_constraints(next_state)
        # The model's ready flag is advisory only. Search readiness is a product
        # policy derived from the authoritative state so sparse requests do not
        # immediately dump a low-value candidate list on the user.
        _ = proposed_ready
        ready = proposed_ready if agent_managed else False
        if not agent_managed:
            consultation = consultation_decision(next_state, message=message)
            ready = consultation.ready
            if extraction_status == "unparsed":
                ready = False
            elif consultation.reply is not None:
                assistant_reply = consultation.reply
            if extraction_status != "model" and not ready:
                previous = self.session.scalar(
                    select(RentalPreferenceTurn)
                    .where(RentalPreferenceTurn.task_id == task_id)
                    .order_by(RentalPreferenceTurn.sequence.desc())
                    .limit(1)
                )
                if (
                    previous
                    and previous.fallback_used
                    and previous.user_message.strip() == message.strip()
                ):
                    assistant_reply = (
                        "这条补充仍没有完全理解清楚；你的原话和已有条件都已保留，未确认的内容不会当作已满足，我不会继续重复追问。"
                        if _CJK.search(message)
                        else "I have not fully understood this update. Your original message and existing preferences are retained; unconfirmed details will not be treated as satisfied. I will not repeat the same question."
                    )
            assistant_reply = extraction_reply(assistant_reply, extraction_status, message)
        response: dict[str, Any] = {
            "reply": assistant_reply,
            "model": model,
            "profile": next_state.profile.value,
            "constraints": constraints,
            "ready": ready,
            "release_id": str(release_id) if release_id else None,
            "fallback_used": fallback_used,
            "extraction_status": extraction_status,
            "preference_revision": next_state.revision,
            "preference_state": next_state.model_dump(mode="json"),
            "preference_facts": [
                f.model_dump(mode="json") for f in preference_facts(next_state)
            ],
            "client_message_id": client_message_id,
            "turn_sequence": task.conversation_turn_sequence,
            "replayed": False,
            "workflow_run_id": str(workflow_run_id) if workflow_run_id else None,
        }
        self.session.add(
            RentalPreferenceTurn(
                task_id=task.id,
                client_message_id=client_message_id,
                request_hash=digest,
                sequence=task.conversation_turn_sequence,
                base_preference_revision=base_revision,
                resulting_preference_revision=next_state.revision,
                user_message=message,
                assistant_reply=assistant_reply,
                patch=patch.model_dump(mode="json"),
                preference_state=next_state.model_dump(mode="json"),
                response_payload=response,
                model=model,
                release_id=release_id,
                workflow_run_id=workflow_run_id,
                fallback_used=fallback_used,
            )
        )
        self.session.flush()
        return response

    def add_response_data(
        self,
        *,
        workflow_run_id: UUID,
        additions: dict[str, Any],
        assistant_reply: str | None = None,
    ) -> dict[str, Any]:
        # Validate the shared public trace contract BEFORE storing a completed
        # reply. Internal diagnostics belong to workflow events, not ad-hoc API
        # fields that can fail response validation after the transaction commits.
        if additions.get("conversation_agent") is not None:
            from api.domain.conversation_agent import AgentTurnTrace
            AgentTurnTrace.model_validate(additions["conversation_agent"])
        turn = self.session.scalar(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.workflow_run_id == workflow_run_id)
            .with_for_update()
        )
        if turn is None:
            raise RentalPreferenceNotFoundError
        response = {**dict(turn.response_payload), **additions}
        if assistant_reply is not None:
            if response.get("extraction_status") == "unparsed" and "PLACE_INFORMATION_REQUEST" not in (response.get("advisor") or {}).get("reason_codes", ()):
                # A sourced location answer needs no preference extraction. Keep
                # its parse telemetry, not a misleading user-facing parse notice.
                # The grounded advisor can describe existing needs, but must
                # retain this turn's parse failure and repeated-failure guidance.
                assistant_reply = f"{turn.assistant_reply} {assistant_reply}"
            assistant_reply = extraction_reply(
                assistant_reply,
                response.get("extraction_status", "model"),
                turn.user_message,
            )
            response["reply"] = assistant_reply
            turn.assistant_reply = assistant_reply
        if "advisor" in additions:
            state = PreferenceState.model_validate(turn.preference_state)
            decision = additions["advisor"]
            state.consultation.last_action = decision["action"]
            state.consultation.policy_version = decision["policy_version"]
            if decision.get("question_context_signature"):
                from api.domain.preferences import AskedQuestion

                new_questions = tuple(
                    AskedQuestion(
                        field=q["field"],
                        context_signature=decision["question_context_signature"],
                    )
                    for q in decision["questions"]
                )
                state.consultation.question_history = (
                    state.consultation.question_history + new_questions
                )[-20:]
            state.consultation.last_question_fields = tuple(
                PreferenceField(q["field"]) for q in decision["questions"]
            )
            task = self.session.get(UserTask, turn.task_id)
            task.preference_state = state.model_dump(mode="json")
            turn.preference_state = state.model_dump(mode="json")
            response["preference_state"] = state.model_dump(mode="json")
        turn.response_payload = response
        self.session.flush()
        return response

    def _owned_task(
        self, user_id: str, task_id: UUID, *, lock: bool = False
    ) -> UserTask:
        statement = select(UserTask).where(
            UserTask.id == task_id, UserTask.user_id == user_id
        )
        if lock:
            statement = statement.with_for_update()
        task = self.session.scalar(statement)
        if task is None:
            raise RentalPreferenceNotFoundError
        return task

    def _existing_turn(
        self, task_id: UUID, client_message_id: str
    ) -> RentalPreferenceTurn | None:
        return self.session.scalar(
            select(RentalPreferenceTurn).where(
                RentalPreferenceTurn.task_id == task_id,
                RentalPreferenceTurn.client_message_id == client_message_id,
            )
        )

    def _state(self, task: UserTask) -> PreferenceState:
        if task.preference_state:
            return PreferenceState.model_validate(task.preference_state)
        return migrate_legacy_state(task.state)


def migrate_legacy_state(snapshot: dict[str, Any] | None) -> PreferenceState:
    constraints = (snapshot or {}).get("constraints")
    if not isinstance(constraints, list):
        return empty_preference_state()
    values: dict[PreferenceField, PreferenceValue] = {}
    pending: dict[PreferenceField, PreferenceClarification] = {}
    for raw in constraints:
        if not isinstance(raw, dict):
            continue
        mapped = _legacy_value(raw)
        if mapped is None:
            continue
        field, value = mapped
        evidence = str(raw.get("value") or raw.get("label") or "legacy preference")[
            :500
        ]
        try:
            values[field] = PreferenceValue(
                field=field,
                value=value,
                strength=(
                    PreferenceStrength.HARD
                    if raw.get("strength") == "hard"
                    else PreferenceStrength.SOFT
                ),
                source_message_id="legacy-task-snapshot",
                evidence_text=evidence,
                source="legacy_task_snapshot",
            )
        except ValueError:
            pending[field] = PreferenceClarification(
                field=field,
                reason="Legacy value requires confirmation before structured use.",
                source_message_id="legacy-task-snapshot",
                evidence_text=evidence,
            )
    return PreferenceState(
        revision=0,
        values=tuple(sorted(values.values(), key=lambda item: item.field.value)),
        pending_clarifications=tuple(
            sorted(pending.values(), key=lambda item: item.field.value)
        ),
        migrated_from_legacy=True,
    )


def _legacy_value(raw: dict[str, Any]) -> tuple[PreferenceField, Any] | None:
    kind = raw.get("kind")
    value = raw.get("value")
    numeric = raw.get("numericValue")
    mapping = {
        "budget": PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        "bedrooms": PreferenceField.BEDROOMS_MINIMUM,
        "area": PreferenceField.LOCATION_AREA,
        "commute": PreferenceField.COMMUTE_MAX_MINUTES,
        "lease": PreferenceField.LEASE_TERM,
        "property": PreferenceField.PROPERTY_TYPE,
        "pets": PreferenceField.POLICY_PETS,
        "rentalMode": PreferenceField.RENTAL_MODE,
        "household": PreferenceField.HOUSEHOLD_OCCUPANTS,
        "school": PreferenceField.DESTINATION_SCHOOL,
        "workplace": PreferenceField.DESTINATION_WORKPLACE,
        "destination": PreferenceField.DESTINATION_FREQUENT,
        "mrt": PreferenceField.TRANSIT_MRT,
        "amenities": PreferenceField.AMENITIES,
        "furnishing": PreferenceField.FURNISHING,
        "priority": PreferenceField.PRIORITY,
        "media": PreferenceField.MEDIA_REQUIRED,
    }
    field = mapping.get(kind)
    if field is None:
        return None
    if field in {
        PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        PreferenceField.BEDROOMS_MINIMUM,
        PreferenceField.COMMUTE_MAX_MINUTES,
        PreferenceField.HOUSEHOLD_OCCUPANTS,
    }:
        return (field, numeric) if numeric is not None else None
    if field == PreferenceField.MEDIA_REQUIRED:
        return field, value == "required"
    if field == PreferenceField.PROPERTY_TYPE:
        normalized = str(value).strip().lower().replace(" ", "_")
        aliases = {"hdb": "hdb_block", "condo": "condominium"}
        return field, aliases.get(normalized, normalized)
    return field, value


_LABELS = {
    PreferenceField.BUDGET_MAX_MONTHLY_SGD: ("budget", "最高月租"),
    PreferenceField.BUDGET_TARGET_MONTHLY_SGD: ("budget", "理想月租"),
    PreferenceField.HOUSEHOLD_PETS: ("pets", "随住宠物"),
    PreferenceField.BEDROOMS_MINIMUM: ("bedrooms", "最少卧室"),
    PreferenceField.BEDROOMS_PREFERRED: ("bedrooms", "加分卧室数"),
    PreferenceField.LOCATION_AREA: ("area", "目标区域"),
    PreferenceField.COMMUTE_MAX_MINUTES: ("commute", "最长通勤"),
    PreferenceField.MOVE_IN_DATE_RANGE: ("moveIn", "入住时间"),
    PreferenceField.LEASE_TERM: ("lease", "租期"),
    PreferenceField.PROPERTY_TYPE: ("property", "房产类型"),
    PreferenceField.POLICY_PETS: ("pets", "宠物要求"),
    PreferenceField.POLICY_COOKING: ("amenities", "做饭要求"),
    PreferenceField.POLICY_VISITORS: ("amenities", "访客要求"),
    PreferenceField.RENTAL_MODE: ("rentalMode", "租住模式"),
    PreferenceField.RENTAL_PRIVACY: ("privacy", "房间要求"),
    PreferenceField.HOUSEHOLD_OCCUPANTS: ("household", "入住人数"),
    PreferenceField.DESTINATION_SCHOOL: ("school", "学校"),
    PreferenceField.DESTINATION_WORKPLACE: ("workplace", "工作地点"),
    PreferenceField.DESTINATION_FREQUENT: ("destination", "常去地点"),
    PreferenceField.COMMUTE_FREQUENCY: ("frequency", "出行频率"),
    PreferenceField.TRANSIT_MRT: ("mrt", "MRT 要求"),
    PreferenceField.AMENITIES: ("amenities", "设施要求"),
    PreferenceField.FURNISHING: ("furnishing", "家具要求"),
    PreferenceField.PRIORITY: ("priority", "推荐优先级"),
    PreferenceField.MEDIA_REQUIRED: ("media", "房源媒体"),
    PreferenceField.LANDLORD_RESIDENT_ACCEPTED: ("amenities", "是否接受屋主同住"),
    PreferenceField.PRIVATE_BATHROOM_REQUIRED: ("amenities", "独立卫生间要求"),
    PreferenceField.COOKING_REQUIRED: ("amenities", "做饭要求"),
    PreferenceField.UTILITIES_INCLUDED_REQUIRED: ("amenities", "水电包含要求"),
    PreferenceField.TWO_OCCUPANTS_REQUIRED: ("household", "双人入住要求"),
    PreferenceField.TWO_OCCUPANT_BUDGET: ("budget", "双人月租上限"),
    PreferenceField.COMMUTE_MODE: ("commute", "交通方式"),
    PreferenceField.COMMUTE_TIME_SEMANTICS: ("commute", "出发或到达"),
    PreferenceField.COMMUTE_TIME_WINDOW: ("commute", "通勤时间范围"),
    PreferenceField.COMMUTE_RECURRING_SCHEDULE: ("commute", "固定通勤时刻"),
}


def project_constraints(state: PreferenceState) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in state.values:
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD and linked_total_budgets(state):
            continue
        kind, label = _LABELS[item.field]
        numeric: float | int | None = None
        value: str
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
            numeric = item.value
            value = f"S${item.value:g} / 月"
            if item.strength == PreferenceStrength.SOFT:
                label = "预算参考"
                value = f"约 S${item.value:g} / 月（可浮动）"
        elif item.field == PreferenceField.BUDGET_TARGET_MONTHLY_SGD:
            numeric = item.value
            value = f"约 S${item.value:g} / 月（理想目标，非硬上限）"
        elif item.field in {
            PreferenceField.BEDROOMS_MINIMUM,
            PreferenceField.BEDROOMS_PREFERRED,
            PreferenceField.HOUSEHOLD_OCCUPANTS,
        }:
            numeric = item.value
            value = str(item.value)
        elif item.field == PreferenceField.COMMUTE_MAX_MINUTES:
            numeric = item.value
            value = f"最多 {item.value:g} 分钟"
            if item.strength == PreferenceStrength.SOFT:
                label = "通勤偏好"
                value = f"期望约 {item.value:g} 分钟（可商量）"
        elif item.field == PreferenceField.MOVE_IN_DATE_RANGE:
            window = DateRange.model_validate(item.value)
            value = _date_range_label(window)
        elif item.field == PreferenceField.PROPERTY_TYPE:
            value = (
                ",".join(item.value)
                if isinstance(item.value, list)
                else str(item.value)
            )
        elif item.field == PreferenceField.RENTAL_PRIVACY:
            value = str(item.value)
            label = {
                "private_room": "独享卧室",
                "shared_room": "搭房",
                "bedspace": "床位",
                "any": "房间隐私不限",
            }[value]
        elif item.field in {
            PreferenceField.LANDLORD_RESIDENT_ACCEPTED,
            PreferenceField.PRIVATE_BATHROOM_REQUIRED,
            PreferenceField.COOKING_REQUIRED,
            PreferenceField.UTILITIES_INCLUDED_REQUIRED,
            PreferenceField.TWO_OCCUPANTS_REQUIRED,
        }:
            value = (
                "接受"
                if item.value
                and item.field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                else "不接受"
                if item.field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                else "需要"
                if item.value
                else "不作要求"
            )
        elif item.field == PreferenceField.POLICY_VISITORS:
            value = {"required": "需要允许访客", "not_required": "不带访客", "flexible": "不作要求"}.get(str(item.value), str(item.value))
        elif item.field == PreferenceField.HOUSEHOLD_PETS:
            value = "不带宠物" if str(item.value).casefold() in {"none", "no", "false"} else str(item.value)
        elif item.field == PreferenceField.COMMUTE_MODE:
            value = {
                "public_transport": "公共交通",
                "walk": "步行",
                "drive": "驾车",
                "cycle": "骑行",
            }[item.value]
        elif item.field == PreferenceField.COMMUTE_TIME_SEMANTICS:
            value = "按出发时间" if item.value == "depart_at" else "按到达时间"
        elif item.field == PreferenceField.COMMUTE_TIME_WINDOW:
            from zoneinfo import ZoneInfo

            window = CommuteTimeWindow.model_validate(item.value)
            value = window.start.astimezone(ZoneInfo("Asia/Singapore")).strftime(
                "%m-%d %H:%M"
            )
            if window.end:
                value += " 至 " + window.end.astimezone(
                    ZoneInfo("Asia/Singapore")
                ).strftime("%m-%d %H:%M")
            value += "（新加坡时间）"
        elif item.field == PreferenceField.COMMUTE_RECURRING_SCHEDULE:
            days = "、".join("一二三四五六日"[day - 1] for day in item.value["weekdays"])
            value = f"每周{days} {item.value['local_time']}（新加坡时间）"
        elif item.field == PreferenceField.TWO_OCCUPANT_BUDGET:
            numeric = item.value
            value = f"S${item.value:g} / 双人每月"
            if item.strength == PreferenceStrength.SOFT:
                label = "双人总预算参考"
                value = f"约 S${item.value:g} / 双人每月（可浮动）"
        elif item.field == PreferenceField.MEDIA_REQUIRED:
            value = "required" if item.value else "not_required"
        else:
            value = str(item.value)
        if isinstance(item.value, bool):
            display = boolean_preference_display(item.field, item.value, item.strength)
            if display:
                label, value = display
        result.append(
            {
                "kind": kind,
                "label": label,
                "value": value,
                "strength": item.strength.value,
                "numericValue": numeric,
                "field": item.field.value,
                "sourceMessageId": item.source_message_id,
            }
        )
    return result


def _date_range_label(window: DateRange) -> str:
    if window.approximate is not None:
        return window.approximate.label()
    if window.earliest == window.latest and window.earliest:
        return window.earliest.isoformat()
    return f"{window.earliest.isoformat() if window.earliest else '不限'} 至 {window.latest.isoformat() if window.latest else '不限'}"


def _has_location(state: PreferenceState) -> bool:
    fields = {item.field for item in state.values}
    return bool(fields & _LOCATION_FIELDS)


def consultation_decision(
    state: PreferenceState, *, message: str
) -> ConsultationDecision:
    from api.domain.rental_advisor import consultation_options, requirement_summary

    options = consultation_options(state, message=message)
    question = options.questions[0] if options.questions else None
    return ConsultationDecision(
        ready=options.can_recommend,
        reply=(requirement_summary(state, message=message) + " " + question.question)
        if question
        else None,
        missing_fields=options.blockers,
    )


def _field_label(field: PreferenceField) -> str:
    return _LABELS.get(field, (field.value, field.value))[1]
