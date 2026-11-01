"""Owned rental adapter for the generic original-input continuation contract."""
from datetime import UTC, datetime

from sqlalchemy import select

from api.persistence.models import RentalPreferenceTurn, RentalWorkflowEvent
from api.platform.continuation import PendingInput, values_fingerprint


def pending_rental_input(session, task, state):
    turns=list(session.scalars(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id==task.id).order_by(RentalPreferenceTurn.sequence.desc()).limit(12)))
    from api.services.rental_displayed_sources import persisted_response_object
    if turns and persisted_response_object(turns[0].response_payload) is None:
        turns = []
    else:
        turns = [turn for turn in turns if persisted_response_object(turn.response_payload) is not None]
    epoch=turns[0].response_payload.get("conversation_agent",{}).get("context_epoch_start_turn",0) if turns else 0
    fingerprint=values_fingerprint(state.model_dump(mode="json")["values"])
    required_source = None
    for turn in turns:
        if turn.sequence < epoch:
            break
        trace=turn.response_payload.get("conversation_agent",{})
        closure = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == turn.workflow_run_id,
            RentalWorkflowEvent.event_type == 'agent.requirement_update_closure').limit(1))
        unresolved_update = bool(closure and closure.payload.get('unresolved_targets')
            and closure.payload.get('business_input_pending', True))
        # A failed recommendation with an applied validated delta is already
        # saved. Only an uncommitted input is eligible for reinterpretation.
        if (turn.patch.get("operations") or turn.patch.get("acknowledgements")) and not unresolved_update:
            # Explicit cancellation of an unsaved field can leave values equal;
            # it still supersedes any older unresolved input.
            return None
        if trace.get("final_answer_valid",True) and not unresolved_update:
            continue
        pending_event = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id==turn.workflow_run_id,
            RentalWorkflowEvent.event_type=="input.pending").limit(1))
        if pending_event is not None:
            required_source = pending_event.payload["source_message_id"]
            continue
        if required_source is not None and turn.client_message_id != required_source:
            continue
        if values_fingerprint(turn.preference_state.get("values",[])) != fingerprint:
            return None
        consumed=session.scalar(select(RentalWorkflowEvent.id).where(
            RentalWorkflowEvent.run_id.in_(select(RentalPreferenceTurn.workflow_run_id).where(RentalPreferenceTurn.task_id==task.id)),
            RentalWorkflowEvent.event_type=="input.recovered",
            RentalWorkflowEvent.payload["source_message_id"].astext==turn.client_message_id).limit(1))
        if consumed:
            return None
        if not 0 <= (datetime.now(UTC)-turn.created_at).total_seconds() <=86400:
            return None
        return PendingInput(source_message_id=turn.client_message_id,message=turn.user_message,
            reported_at=turn.created_at,accepted_values_fingerprint=fingerprint,
            source_sequence=turn.sequence,expected_revision=state.revision)
    return None
