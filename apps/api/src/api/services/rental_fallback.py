from __future__ import annotations

import re
from dataclasses import dataclass

from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    RentalProfile,
)


@dataclass(frozen=True)
class EvidenceOnlyPreferenceFallback:
    """A bounded fallback for invalid structured model output.

    The fallback only accepts literal, locally validated signals. It never invents
    listing facts and never retries the provider, so the per-turn model-call budget
    remains unchanged.
    """

    reply: str
    patch: PreferencePatch
    profile: RentalProfile | None
    ready: bool


_SCHOOL = re.compile(
    r"(?<![A-Za-z0-9])(NUS|NTU|SMU|SUTD|SIT|SUSS)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_PRICE_PRIORITY = re.compile(
    r"比较便宜|便宜(?:一点|一些|些)?|价格优先|低价|最便宜|"
    r"affordable|cheaper|cheap(?:est)?|lowest\s+price|budget[- ]friendly",
    re.IGNORECASE,
)
_BUDGET = re.compile(
    r"(?:预算|最多|上限|不超过|max(?:imum)?|budget)\s*(?:是|为|约|大概|around|of)?\s*"
    r"(?:SGD|S\$|\$)?\s*([0-9]{3,5})(?:\s*(?:新币|元|sgd))?",
    re.IGNORECASE,
)
_SHARED = re.compile(r"合租|单间|租房间|shared|room\s+rent", re.IGNORECASE)
_WHOLE_UNIT = re.compile(r"整租|整套|whole\s+unit|entire\s+(?:unit|home)", re.IGNORECASE)
_STUDENT = re.compile(r"我是.{0,12}(?:学生|留学生)|I(?:'m| am).{0,12}student", re.IGNORECASE)
_LOCATION_FIELDS = {
    PreferenceField.LOCATION_AREA,
    PreferenceField.DESTINATION_SCHOOL,
    PreferenceField.DESTINATION_WORKPLACE,
}


def evidence_only_preference_fallback(
    *,
    message: str,
    client_message_id: str,
    state: PreferenceState,
) -> EvidenceOnlyPreferenceFallback:
    operations: list[PreferenceOperation] = []

    school_matches = list(_SCHOOL.finditer(message))
    schools = {item.group(0).upper() for item in school_matches}
    school = school_matches[0] if len(schools) == 1 else None
    if school is not None:
        evidence = school.group(0)
        operations.append(
            _set(
                PreferenceField.DESTINATION_SCHOOL,
                evidence.upper(),
                PreferenceStrength.HARD,
                client_message_id,
                evidence,
            )
        )

    budget = _BUDGET.search(message)
    budget_value = float(budget.group(1)) if budget else None
    if budget and budget_value and budget_value <= 100_000:
        operations.append(
            _set(
                PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                budget_value,
                PreferenceStrength.HARD,
                client_message_id,
                budget.group(0),
            )
        )
    elif price := _PRICE_PRIORITY.search(message):
        operations.append(
            _set(
                PreferenceField.PRIORITY,
                "price",
                PreferenceStrength.SOFT,
                client_message_id,
                price.group(0),
            )
        )

    whole_unit = _WHOLE_UNIT.search(message)
    shared = _SHARED.search(message)
    rental_mode = whole_unit or shared
    if rental_mode and not (whole_unit and shared):
        operations.append(
            _set(
                PreferenceField.RENTAL_MODE,
                "whole_unit" if whole_unit else "shared",
                PreferenceStrength.HARD,
                client_message_id,
                rental_mode.group(0),
            )
        )

    profile = RentalProfile.STUDENT if _STUDENT.search(message) else None
    effective_fields = {item.field for item in state.values}
    effective_fields.update(
        item.field for item in operations if item.op == "set"
    )
    has_location = bool(effective_fields & _LOCATION_FIELDS)
    ready = (
        has_location
        and PreferenceField.BUDGET_MAX_MONTHLY_SGD in effective_fields
        and PreferenceField.RENTAL_MODE in effective_fields
    )
    is_chinese = bool(re.search(r"[\u3400-\u9fff]", message))
    if operations:
        reply = (
            "我已按你明确提供的条件继续筛选。补充每月预算上限，以及整租还是合租，可以让结果更准确。"
            if is_chinese
            else "I kept the requirements you stated and will continue filtering. Add a monthly budget cap and whether you want a whole unit or shared room for more precise results."
        )
    else:
        reply = (
            "我暂时无法可靠解析这句话中的新条件。请换一种说法告诉我目标区域或学校、预算，以及整租还是合租。"
            if is_chinese
            else "I could not reliably parse new requirements from that message. Please rephrase the target area or school, budget, and whether you want a whole unit or shared room."
        )
    return EvidenceOnlyPreferenceFallback(
        reply=reply,
        patch=PreferencePatch(
            base_revision=state.revision,
            operations=tuple(operations),
        ),
        profile=profile,
        ready=ready,
    )


def _set(
    field: PreferenceField,
    value: object,
    strength: PreferenceStrength,
    client_message_id: str,
    evidence: str,
) -> PreferenceOperation:
    return PreferenceOperation(
        op="set",
        field=field,
        value=value,
        strength=strength,
        source_message_id=client_message_id,
        evidence_text=evidence,
    )
