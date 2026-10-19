"""Typed read view of PostgreSQL's existing authority, never a second store."""

from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.domain.preferences import (
    PreferenceField,
    PreferenceImportance,
    PreferenceState,
)


class FactModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PreferenceEvidence(FactModel):
    turn_id: str
    quote: str
    span: tuple[int, int] | None = None
    source: Literal["user_message", "legacy_task_snapshot"] = "user_message"


class PreferenceFact(FactModel):
    field: PreferenceField
    value: Any = None
    strength: Literal["hard", "soft", "flexible"] | None = None
    importance: PreferenceImportance = PreferenceImportance.IMPORTANT
    status: Literal["confirmed", "ambiguous", "declined", "unknown"]
    evidence: PreferenceEvidence | None = None
    importance_evidence: PreferenceEvidence | None = None
    importance_policy: str = "importance-v1"
    updated_at: AwareDatetime | None = None
    task_revision: int = Field(ge=0)
    value_revision: int | None = Field(default=None, ge=0)
    pending_clarification: bool = False
    answer_declined: bool = False


def preference_facts(state: PreferenceState) -> tuple[PreferenceFact, ...]:
    values = {item.field: item for item in state.values}
    pending = {item.field: item for item in state.pending_clarifications}
    acknowledgements = {
        item.field: item for item in state.consultation.acknowledgements
    }
    result = []
    for field in PreferenceField:
        value, clarification, ack = (
            values.get(field),
            pending.get(field),
            acknowledgements.get(field),
        )
        common = {
            "field": field,
            "task_revision": state.revision,
            "pending_clarification": clarification is not None,
            "answer_declined": ack is not None and ack.status == "declined",
        }
        if value is not None and not (ack and ack.status == "flexible"):
            result.append(
                PreferenceFact(
                    **common,
                    value=value.value,
                    strength=value.strength.value,
                    importance=value.importance,
                    status="confirmed",
                    evidence=PreferenceEvidence(
                        turn_id=value.source_message_id,
                        quote=value.evidence_text,
                        span=value.evidence_span,
                        source=value.source,
                    ),
                    importance_evidence=PreferenceEvidence(
                        turn_id=value.importance_source_message_id,
                        quote=value.importance_evidence_text,
                    )
                    if value.importance_source_message_id
                    and value.importance_evidence_text
                    else None,
                    updated_at=value.updated_at,
                    value_revision=value.task_revision,
                )
            )
        elif ack is not None:
            result.append(
                PreferenceFact(
                    **common,
                    status="confirmed" if ack.status == "flexible" else "declined",
                    strength="flexible" if ack.status == "flexible" else None,
                    evidence=PreferenceEvidence(
                        turn_id=ack.source_message_id, quote=ack.evidence_text
                    ),
                )
            )
        elif clarification is not None:
            result.append(
                PreferenceFact(
                    **common,
                    status="ambiguous",
                    evidence=PreferenceEvidence(
                        turn_id=clarification.source_message_id,
                        quote=clarification.evidence_text,
                    ),
                )
            )
        else:
            result.append(PreferenceFact(**common, status="unknown"))
    return tuple(result)
