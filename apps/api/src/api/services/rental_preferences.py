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

from api.domain.preferences import (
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
        turns = self.session.scalars(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.task_id == task.id)
            .order_by(RentalPreferenceTurn.sequence.desc())
            .limit(6)
        ).all()
        recent: list[dict[str, str]] = []
        for turn in reversed(turns):
            recent.extend(
                (
                    {"role": "user", "content": turn.user_message},
                    {"role": "assistant", "content": turn.assistant_reply},
                )
            )
        return PreparedPreferenceTurn(
            state=state,
            request_hash=digest,
            recent_messages=tuple(recent),
        )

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
        try:
            transition = apply_preference_patch(
                state,
                patch,
                client_message_id=client_message_id,
                user_message=message,
                proposed_profile=proposed_profile,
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
                    "这条信息仍未能完整解析，已确认的条件已保留，我不会继续重复追问。请把尚未识别的条件单独写出，例如“区域：大巴窑”，或稍后重试。"
                    if _CJK.search(message)
                    else "I still could not fully parse this message. Confirmed preferences are preserved; I will not repeat the same question. Please state one unrecognized detail at a time, for example: area: Toa Payoh, or try again later."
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
        turn = self.session.scalar(
            select(RentalPreferenceTurn)
            .where(RentalPreferenceTurn.workflow_run_id == workflow_run_id)
            .with_for_update()
        )
        if turn is None:
            raise RentalPreferenceNotFoundError
        response = {**dict(turn.response_payload), **additions}
        if assistant_reply is not None:
            assistant_reply = extraction_reply(
                assistant_reply,
                response.get("extraction_status", "model"),
                turn.user_message,
            )
            response["reply"] = assistant_reply
            turn.assistant_reply = assistant_reply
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
    PreferenceField.BEDROOMS_MINIMUM: ("bedrooms", "最少卧室"),
    PreferenceField.LOCATION_AREA: ("area", "目标区域"),
    PreferenceField.COMMUTE_MAX_MINUTES: ("commute", "最长通勤"),
    PreferenceField.MOVE_IN_DATE_RANGE: ("moveIn", "入住时间"),
    PreferenceField.LEASE_TERM: ("lease", "租期"),
    PreferenceField.PROPERTY_TYPE: ("property", "房产类型"),
    PreferenceField.POLICY_PETS: ("pets", "宠物要求"),
    PreferenceField.POLICY_COOKING: ("amenities", "做饭要求"),
    PreferenceField.POLICY_VISITORS: ("amenities", "访客要求"),
    PreferenceField.RENTAL_MODE: ("rentalMode", "租住模式"),
    PreferenceField.HOUSEHOLD_OCCUPANTS: ("household", "入住人数"),
    PreferenceField.DESTINATION_SCHOOL: ("school", "学校"),
    PreferenceField.DESTINATION_WORKPLACE: ("workplace", "工作地点"),
    PreferenceField.TRANSIT_MRT: ("mrt", "MRT 要求"),
    PreferenceField.AMENITIES: ("amenities", "设施要求"),
    PreferenceField.FURNISHING: ("furnishing", "家具要求"),
    PreferenceField.PRIORITY: ("priority", "推荐优先级"),
    PreferenceField.MEDIA_REQUIRED: ("media", "房源媒体"),
}


def project_constraints(state: PreferenceState) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in state.values:
        kind, label = _LABELS[item.field]
        numeric: float | int | None = None
        value: str
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
            numeric = item.value
            value = f"S${item.value:g} / 月"
            if item.strength == PreferenceStrength.SOFT:
                label = "预算参考"
                value = f"约 S${item.value:g} / 月（可浮动）"
        elif item.field in {
            PreferenceField.BEDROOMS_MINIMUM,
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
        elif item.field == PreferenceField.MEDIA_REQUIRED:
            value = "required" if item.value else "not_required"
        else:
            value = str(item.value)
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
    if window.earliest == window.latest and window.earliest:
        return window.earliest.isoformat()
    return f"{window.earliest.isoformat() if window.earliest else '不限'} 至 {window.latest.isoformat() if window.latest else '不限'}"


def _has_location(state: PreferenceState) -> bool:
    fields = {item.field for item in state.values}
    return bool(fields & _LOCATION_FIELDS)


def consultation_decision(
    state: PreferenceState, *, message: str
) -> ConsultationDecision:
    """Apply the deterministic minimum-information gate for recommendations.

    A normal recommendation needs a location, an explicit monthly budget cap,
    and a rental mode. Users can deliberately bypass optional discovery with an
    immediate-results/flexible response, but a model cannot bypass the gate by
    setting ``ready=true``.
    """

    chinese = bool(_CJK.search(message)) or any(
        _CJK.search(item.evidence_text) for item in state.values
    )
    if state.pending_clarifications:
        clarification = state.pending_clarifications[0]
        return ConsultationDecision(
            ready=False,
            reply=(
                f"我还需要先确认「{_field_label(clarification.field)}」："
                f"{clarification.reason}"
                if chinese
                else f"I still need to clarify {clarification.field.value}: "
                f"{clarification.reason}"
            ),
        )

    fields = {item.field for item in state.values}
    missing: list[PreferenceField] = []
    if not fields & _LOCATION_FIELDS:
        missing.append(PreferenceField.LOCATION_AREA)
    if PreferenceField.BUDGET_MAX_MONTHLY_SGD not in fields:
        missing.append(PreferenceField.BUDGET_MAX_MONTHLY_SGD)
    if PreferenceField.RENTAL_MODE not in fields:
        missing.append(PreferenceField.RENTAL_MODE)

    has_location = not missing or PreferenceField.LOCATION_AREA not in missing
    if has_location and _IMMEDIATE_SEARCH.search(message):
        return ConsultationDecision(ready=True, reply=None)
    if not missing:
        return ConsultationDecision(ready=True, reply=None)

    questions: list[str] = []
    if PreferenceField.LOCATION_AREA in missing:
        questions.append(
            "你主要想住在哪个区域，或靠近哪所学校/工作地点？"
            if chinese
            else "Which area, school, or workplace should the home be near?"
        )
    if PreferenceField.BUDGET_MAX_MONTHLY_SGD in missing:
        questions.append(
            "你的每月预算范围或最高上限大约是多少？"
            if chinese
            else "What monthly budget range or maximum should I use?"
        )
    if PreferenceField.RENTAL_MODE in missing:
        questions.append(
            "你想整租一套，还是合租/租单间？"
            if chinese
            else "Do you want a whole unit or a shared room?"
        )
    if (
        len(questions) < 3
        and fields
        & {PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_WORKPLACE}
        and PreferenceField.COMMUTE_MAX_MINUTES not in fields
    ):
        questions.append(
            "你能接受的最长通勤时间是多少？"
            if chinese
            else "What is the longest commute you would accept?"
        )

    known = {item.field: item for item in state.values}
    acknowledgements: list[str] = []
    destination = (
        known.get(PreferenceField.DESTINATION_SCHOOL)
        or known.get(PreferenceField.DESTINATION_WORKPLACE)
        or known.get(PreferenceField.LOCATION_AREA)
    )
    if destination is not None:
        acknowledgements.append(
            f"我先记下靠近 {destination.value}"
            if chinese
            else f"I've noted that it should be near {destination.value}"
        )
    if (
        PreferenceField.PRIORITY in known
        and known[PreferenceField.PRIORITY].value == "price"
    ):
        acknowledgements.append(
            "并以价格为优先" if chinese else "with price as the priority"
        )
    prefix = ("，" if chinese else ", ").join(acknowledgements)
    if prefix:
        prefix += "。" if chinese else ". "
    return ConsultationDecision(
        ready=False,
        reply=(
            prefix
            + (
                "为了避免一次给你太多不合适的房源，我想先确认："
                if chinese
                else "To avoid showing a long list of unsuitable homes, please confirm: "
            )
            + " ".join(questions[:3])
        ),
        missing_fields=tuple(missing),
    )


def _field_label(field: PreferenceField) -> str:
    return _LABELS.get(field, (field.value, field.value))[1]
