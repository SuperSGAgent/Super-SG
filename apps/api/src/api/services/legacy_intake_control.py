"""Persist an admitted legacy resume even when intake prevents discovery.

This read/write projection never supplies a v2 purpose or starts any tool.
The proof joins the original owned request, successful legacy response and
actual server intake admission; a bare mode flag is not consent.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.domain.rental_followthrough import valid_resume_quote
from api.domain.rental_selection import (
    affirmative_request_clauses,
    current_user_request_occurrence,
)
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    UserTask,
)
from api.services.rental_preferences import request_hash


class LegacyIntakeResumeProof(BaseModel):
    model_config = ConfigDict(extra='forbid', populate_by_name=True)
    schema_version: Literal['rental-legacy-intake-resume-proof-v1'] = Field(alias='schema')
    paused: Literal[False]
    owner_id: str
    task_id: str
    run_id: str
    source_message_id: str
    base_revision: int = Field(ge=0, strict=True)
    request_hash: str
    epoch: int = Field(ge=0, strict=True)
    quote: str
    span: tuple[int, int]
    admission_event_sequence: int = Field(gt=0, strict=True)


def legacy_intake_resume_mode(session, *, run, user_id, message, epoch):
    admission = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == run.id,
        RentalWorkflowEvent.event_type == 'agent.intake_required')
        .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
    if (admission is None or admission.payload.get('tool_executed') is not False
            or not admission.payload.get('missing_fields')):
        return None
    for raw, offset in affirmative_request_clauses(message):
        quote = raw.strip()
        start = offset + len(raw) - len(raw.lstrip())
        span = (start, start + len(quote))
        if (valid_resume_quote(quote, message)
                and current_user_request_occurrence(message, quote, span, personal_execution=False)):
            return LegacyIntakeResumeProof(schema='rental-legacy-intake-resume-proof-v1',
                paused=False, owner_id=str(user_id), task_id=str(run.task_id), run_id=str(run.id),
                source_message_id=run.client_message_id, base_revision=run.expected_preference_revision,
                request_hash=run.request_hash, epoch=epoch, quote=quote, span=span,
                admission_event_sequence=admission.sequence).model_dump(mode='json', by_alias=True)
    return None


def proven_legacy_intake_resume(session, event, run, *, user_id, task_id, epoch):
    try:
        proof = LegacyIntakeResumeProof.model_validate(event.payload)
    except (ValueError, TypeError):
        return False
    task = session.get(UserTask, task_id)
    if (task is None or task.user_id != user_id or run.task_id != task_id or run.status != 'completed'
            or (proof.owner_id, proof.task_id, proof.run_id, proof.source_message_id,
                proof.base_revision, proof.request_hash, proof.epoch) != (
                str(user_id), str(task_id), str(run.id), run.client_message_id,
                run.expected_preference_revision, run.request_hash, epoch)):
        return False
    turn = session.scalar(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.workflow_run_id == run.id,
        RentalPreferenceTurn.task_id == task_id,
        RentalPreferenceTurn.client_message_id == run.client_message_id))
    if turn is None:
        return False
    trace = turn.response_payload.get('conversation_agent') or {}
    if (trace.get('version') != 'conversation-agent-v1' or trace.get('errors') != []
            or trace.get('final_answer_valid') is not True or trace.get('context_epoch_start_turn', 0) != epoch
            or turn.base_preference_revision != proof.base_revision
            or turn.request_hash != proof.request_hash
            or request_hash(task_id=task_id, client_message_id=run.client_message_id,
                base_revision=proof.base_revision, message=turn.user_message) != proof.request_hash
            or turn.user_message[slice(*proof.span)] != proof.quote
            or not valid_resume_quote(proof.quote, turn.user_message)
            or not current_user_request_occurrence(turn.user_message, proof.quote,
                proof.span, personal_execution=False)):
        return False
    admission = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == run.id,
        RentalWorkflowEvent.event_type == 'agent.intake_required',
        RentalWorkflowEvent.sequence == proof.admission_event_sequence))
    return (admission is not None and admission.sequence < event.sequence
        and admission.payload.get('tool_executed') is False
        and bool(admission.payload.get('missing_fields')))
