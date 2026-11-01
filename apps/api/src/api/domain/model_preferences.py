"""Canonical reducer for model-owned semantics; no language/intent heuristics.

The model proposes meaning. This layer checks identity, typed bounds, literal source
spans, aggregate invariants and provenance, then applies exactly that delta. It never
turns a question into an update, extracts a replacement number, or changes strength.
"""
import re
from datetime import UTC, datetime

from api.domain.preferences import (
    PreferenceField,
    PreferencePatchError,
    PreferenceState,
    PreferenceStrength,
    PreferenceTransition,
    PreferenceValue,
    linked_total_budgets,
)


def apply_model_preference_patch(prior, patch, *, client_message_id, user_message,
                                 proposed_profile, accepted_at=None, evidence_messages=None, reference_dates=None,
                                 actor_context=None, owned_context=None, reset_reduction=None):
    if reset_reduction is not None:
        from api.domain.reset_reduction import ResetReduction
        if not isinstance(reset_reduction, ResetReduction):
            raise ValueError('RESET_REDUCTION_SERVER_COMMAND_REQUIRED')
        reset_reduction.validate(prior=prior, patch=patch, message=user_message,
                                 source_id=client_message_id)
    if actor_context is not None:
        from api.domain.renter_actor import validate_renter_actor_context
        validate_renter_actor_context(actor_context, owned_context=owned_context, message=user_message)
    if patch.base_revision != prior.revision:
        raise PreferencePatchError("stale preference revision", path="patch.base_revision", reason="stale_revision")
    values = {v.field: v for v in prior.values}
    pending = {v.field: v for v in prior.pending_clarifications}
    acknowledgements = {v.field: v for v in prior.consultation.acknowledgements}
    now = accepted_at or datetime.now(UTC)
    operations = list(patch.operations)
    # Legacy ordinary/pair budget fields can encode the SAME total budget.
    # Synchronize only a previously proven alias, not a new semantic inference.
    budgets = {PreferenceField.BUDGET_MAX_MONTHLY_SGD, PreferenceField.TWO_OCCUPANT_BUDGET}
    updates = [o for o in operations if o.field in budgets]
    if len(updates) == 1 and linked_total_budgets(prior):
        operations.append(updates[0].model_copy(update={"field": next(iter(budgets - {updates[0].field}))}))

    evidence_messages = evidence_messages or {}
    reference_dates = reference_dates or {}
    def source(item):
        return user_message if item.source_message_id == client_message_id else evidence_messages.get(item.source_message_id)
    def grounded(item, path):
        text = source(item)
        if text is None or item.evidence_text not in text:
            raise PreferencePatchError("source must be the current quoted user report",
                path=path, reason="ungrounded_evidence", field=item.field)

    for i, op in enumerate(operations):
        grounded(op, f"patch.operations.{i}")
        from api.domain.preference_evidence_contract import (
            household_evidence_text,
            validate_requirement_evidence,
        )
        if reset_reduction is None or not reset_reduction.owns(op):
            validate_requirement_evidence(op, i, source_text=source(op),
                pending_question_fields=prior.consultation.last_question_fields,
                actor_context=actor_context if op.source_message_id == client_message_id else None)
        evidence_text = household_evidence_text(op, source(op),
            pending_question_fields=prior.consultation.last_question_fields,
            actor_context=actor_context if op.source_message_id == client_message_id else None)
        pending.pop(op.field, None)
        acknowledgements.pop(op.field, None)
        if op.op == "remove":
            values.pop(op.field, None)
            continue
        numeric_fields = budgets | {PreferenceField.BUDGET_TARGET_MONTHLY_SGD,
            PreferenceField.BEDROOMS_MINIMUM, PreferenceField.BEDROOMS_PREFERRED, PreferenceField.COMMUTE_MAX_MINUTES}
        if op.field in numeric_fields and not re.search(
                r"\d|[零〇一二两三四五六七八九十百千万半]|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|half|quarter|hundred|thousand)\b",
                op.evidence_text, re.IGNORECASE):
            raise PreferencePatchError("a numeric requirement needs a quantity in its user quote, not an inferred default",
                path=f"patch.operations.{i}.value", reason="numeric_quantity_not_quoted", field=op.field)
        if op.field in budgets | {PreferenceField.HOUSEHOLD_OCCUPANTS} and op.strength != PreferenceStrength.HARD:
            raise PreferencePatchError("a capacity floor or budget ceiling is a hard bound; use the target field for an ideal budget",
                path=f"patch.operations.{i}.strength", reason="bound_requires_hard_strength", field=op.field)
        if op.field == PreferenceField.MOVE_IN_DATE_RANGE:
            from api.domain.date_precision import validate_move_in_precision
            from api.domain.requirement_semantics import singapore_today
            validate_move_in_precision(op.value, op.evidence_text,
                today=reference_dates.get(op.source_message_id) or singapore_today())
        start = source(op).find(evidence_text)
        values[op.field] = PreferenceValue(field=op.field, value=op.value, strength=op.strength,
            source_message_id=op.source_message_id, evidence_text=evidence_text,
            importance=op.importance or (values[op.field].importance if op.field in values else "important"),
            updated_at=now, task_revision=prior.revision + 1,
            evidence_span=(start, start + len(evidence_text)),
            importance_source_message_id=op.source_message_id if op.importance else None,
            importance_evidence_text=op.evidence_text if op.importance else None)
    for i, clarification in enumerate(patch.clarifications):
        grounded(clarification, f"patch.clarifications.{i}")
        pending[clarification.field] = clarification
    for i, ack in enumerate(patch.acknowledgements):
        grounded(ack, f"patch.acknowledgements.{i}")
        if ack.status == "flexible" and ack.field in values and values[ack.field].strength == PreferenceStrength.HARD:
            raise PreferencePatchError("flexibility must explicitly update or remove a hard condition",
                path=f"patch.acknowledgements.{i}", reason="conflicting_acknowledgement", field=ack.field)
        acknowledgements[ack.field] = ack
        pending.pop(ack.field, None)
    cap = values.get(PreferenceField.BUDGET_MAX_MONTHLY_SGD)
    target = values.get(PreferenceField.BUDGET_TARGET_MONTHLY_SGD)
    if cap and target and target.value > cap.value:
        raise PreferencePatchError("ideal budget exceeds unchanged ceiling", path="patch.operations",
            reason="target_exceeds_ceiling", field=PreferenceField.BUDGET_TARGET_MONTHLY_SGD)
    return PreferenceTransition(state=PreferenceState(revision=prior.revision + 1,
        profile=proposed_profile or prior.profile,
        values=tuple(sorted(values.values(), key=lambda v: v.field.value)),
        pending_clarifications=tuple(sorted(pending.values(), key=lambda v: v.field.value)),
        migrated_from_legacy=prior.migrated_from_legacy,
        consultation=prior.consultation.model_copy(update={"acknowledgements": tuple(acknowledgements.values()),
                                                       "policy_version": "conversation-agent-v1"})),
        changed=bool(operations or patch.clarifications or patch.acknowledgements or proposed_profile))
