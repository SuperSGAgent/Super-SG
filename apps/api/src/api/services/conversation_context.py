"""Owner-scoped read view; original reports, not keyword-selected pseudo memory."""
from sqlalchemy import select

from api.domain.candidate_discovery import (
    ComparisonHistory,
    DiscoveryHistory,
    discovery_identity,
)
from api.domain.conversation_agent import ContextNote, ConversationContext
from api.domain.journeys import JourneyState
from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)
from api.services.rental_preferences import RentalPreferenceService


def completed_comparison_groups(result, *, task_id, identity):
    """Cross-turn attempted-work ledger, excluding locally denied calls."""
    groups = {}
    for child in result.get("route_observations", []):
        if child.get("reason") in {"ROUTE.CALL_BUDGET_EXHAUSTED", "ROUTE.CONCURRENCY_LIMIT"}:
            continue
        binding = child.get("binding", {})
        catalog = binding.get("catalog_revision") or result.get("catalog_revision")
        owned = binding.get("task_id") == str(task_id) or (not binding and result.get("preference_identity") == identity)
        listing_id = binding.get("listing_id") or child.get("listing", {}).get("listing_id")
        if catalog and owned and listing_id and child.get("preference_identity") == identity:
            groups.setdefault(catalog, []).append(listing_id)
    return groups


def displayed_historical_rows(payload):
    """Recover displayed cards/explicit selections, never an internal search frontier.

    Mirror recommendationCandidates and the rental-intake card limits. Legacy
    progressive recommendations displayed confirmed/needs-confirmation cards;
    modern empty shortlists are authoritative even with hundreds of raw rows.
    Advisor selections also occur in the delivered prose, so retain those IDs
    beyond the card limit, but only when bound to this stored search result.
    """
    agent = payload.get("conversation_agent") or {}
    if agent.get("final_answer_valid") is False:
        return []
    recommendation = payload.get("recommendation") or {}
    rows = (recommendation.get("search_result") or {}).get("listings", [])
    by_id = {row["listing_id"]: row for row in rows if row.get("listing_id")}
    advisor = recommendation.get("advisor") or {}
    cards = [card for field in ("confirmed_matches", "alternatives", "preview", "needs_confirmation")
             for card in recommendation.get(field, [])]
    visible_ids = list(dict.fromkeys(
        card.get("listing", {}).get("listing_id") for card in cards
        if card.get("listing", {}).get("listing_id") in by_id
    ))[:6 if advisor else 3]
    displayed_ids = dict.fromkeys([*visible_ids, *advisor.get("candidate_ids", [])])
    return [by_id[key] for key in displayed_ids if key in by_id]


def proven_task_search_mode(session, *, user_id, task_id, epoch):
    """Read existing owned control authority, not bounded dialogue/reply validity.

    Even an interrupted turn can commit a restrictive stop. Unproved mode
    records cannot revoke it; a false record needs accepted current resume.
    """
    from uuid import UUID

    from api.domain.rental_followthrough import valid_resume_quote
    from api.domain.rental_progressive import RentalTaskState
    from api.domain.rental_selection import current_user_request_occurrence
    from api.services.rental_preferences import request_hash
    from api.services.rental_task_lifecycle import CHECKPOINT_EVENT, digest

    modes = session.scalars(select(RentalWorkflowEvent).join(RentalWorkflowRun,
        RentalWorkflowRun.id == RentalWorkflowEvent.run_id).where(
        RentalWorkflowRun.task_id == task_id,
        RentalWorkflowEvent.event_type == 'assistance.search_mode')
        .order_by(RentalWorkflowEvent.created_at.desc(),
            RentalWorkflowRun.created_at.desc(), RentalWorkflowEvent.sequence.desc()))
    for event in modes:
        data = event.payload
        if isinstance(data, dict) and data.get('schema') == 'rental-legacy-intake-resume-proof-v1':
            from api.services.legacy_intake_control import proven_legacy_intake_resume
            run = session.get(RentalWorkflowRun, event.run_id)
            if run is not None and proven_legacy_intake_resume(session, event, run,
                    user_id=user_id, task_id=task_id, epoch=epoch):
                return False
            continue
        if (not isinstance(data, dict)
                or data.get('schema') != 'rental-search-mode-proof-v1'
                or data.get('owner_id') != str(user_id) or data.get('task_id') != str(task_id)
                or data.get('run_id') != str(event.run_id) or data.get('epoch') != epoch):
            continue
        run = session.get(RentalWorkflowRun, event.run_id)
        sequence, message = data.get('checkpoint_sequence'), data.get('current_message')
        if (type(sequence) is not int or not 0 < sequence < event.sequence
                or not isinstance(message, str) or type(data.get('paused')) is not bool
                or data.get('source_message_id') != run.client_message_id
                or data.get('base_revision') != run.expected_preference_revision
                or data.get('request_hash') != run.request_hash
                or request_hash(task_id=task_id, client_message_id=run.client_message_id,
                    base_revision=run.expected_preference_revision, message=message) != run.request_hash):
            continue
        proof = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.sequence == sequence,
            RentalWorkflowEvent.event_type == CHECKPOINT_EVENT))
        if (proof is None or not isinstance(proof.payload, dict) or digest(proof.payload) != data.get('checkpoint_sha256')
                or proof.payload.get('schema') != 'rental-task-checkpoint-v2'):
            continue
        try:
            state = RentalTaskState.model_validate(proof.payload['state'])
            if state.version != 'rental-task-checkpoint-v2':
                continue
            if (state.owner_id, state.task_id, state.run_id, state.message_id,
                    state.base_revision, state.epoch, state.search_paused) != (
                    str(user_id), str(task_id), str(run.id), run.client_message_id,
                    run.expected_preference_revision, epoch, data['paused']):
                continue
            UUID(state.task_id)  # Do not accept a foreign-shaped task locator.
            if data['paused']:
                if state.accepted_control is None:
                    continue
                state.accept_control(state.accepted_control, message=message,
                    owned_context={key: getattr(state, key)
                        for key in ('owner_id', 'task_id', 'message_id', 'epoch')})
            else:
                purpose = state.purpose
                if (purpose is None or purpose.control != 'resume'
                        or purpose.control_span is None
                        or not valid_resume_quote(purpose.control_quote, message)
                        or not current_user_request_occurrence(message, purpose.control_quote,
                            purpose.control_span, personal_execution=False)):
                    continue
            return data['paused']
        except (ValueError, TypeError, KeyError):
            continue  # A damaged/foreign proof confers no control authority.
    return None


def load_conversation_context(session, *, user_id, task_id):
    service = RentalPreferenceService(session)
    task = service._owned_task(user_id, task_id)
    turns = list(session.scalars(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id == task.id,
    ).order_by(RentalPreferenceTurn.sequence.desc()).limit(12)))
    from api.services.rental_displayed_sources import persisted_response_object
    if turns and persisted_response_object(turns[0].response_payload) is None:
        turns = []
    else:
        turns = [turn for turn in turns if persisted_response_object(turn.response_payload) is not None]
    notes = ()
    epoch = 0
    if turns:
        epoch = turns[0].response_payload.get("conversation_agent", {}).get("context_epoch_start_turn", 0)
        notes = tuple(ContextNote.model_validate(n) for n in
                      turns[0].response_payload.get("conversation_agent", {}).get("notes", ()))
    selected, chars = [], 0
    for t in turns:
        if t.sequence < epoch:
            break
        size = min(len(t.user_message), 4000) + min(len(t.assistant_reply), 4000)
        if chars + size > 18000:
            break
        selected.append(t)
        chars += size
    recent = tuple(m for t in reversed(selected) for m in (
        {"role": "user", "content": t.user_message[:4000]},
        {"role": "assistant", "content": t.assistant_reply[:4000]},
    ))
    historical_refs = {}
    for turn in turns:
        if turn.sequence < epoch:
            break
        # Historical ownership means previously displayed, not merely retrieved.
        # These references grant source revalidation, never current source facts.
        from api.services.rental_displayed_sources import EVENT, proven_displayed_rows
        proof = session.scalar(select(RentalWorkflowEvent).where(
            RentalWorkflowEvent.run_id == turn.workflow_run_id,
            RentalWorkflowEvent.event_type == EVENT))
        delivered = []
        if proof is not None:
            run = session.get(RentalWorkflowRun, turn.workflow_run_id)
            reads = session.scalars(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == turn.workflow_run_id,
                RentalWorkflowToolRun.task_id == task.id,
                RentalWorkflowToolRun.tool_name.in_(("listings.search", "listings.detail")),
                RentalWorkflowToolRun.status == "succeeded"))
            delivered = proven_displayed_rows(proof.payload, turn=turn, run=run,
                tool_runs=reads, owner_id=user_id, task_id=task.id, epoch=epoch)
        for row in [*displayed_historical_rows(turn.response_payload), *delivered]:
            if row["listing_id"] not in historical_refs and len(historical_refs) < 32:
                historical_refs[row["listing_id"]] = {"listing_id": row["listing_id"],
                    "previously_selected": "false" if row.get("displayed_name") else "true",
                    "display_sequence": str(turn.sequence),
                    "latest_turn_sequence": str(turns[0].sequence),
                    "presentation_role": "disclosed" if row.get("displayed_name") else "selected",
                    "displayed_name": row.get("displayed_name", ""),
                    "title": (row.get("title") or "")[:200], "authority": "historical_reference_not_current_fact"}
    journey = None
    for turn in selected:
        if not turn.response_payload.get("conversation_agent", {}).get("final_answer_valid", False):
            continue
        observations = session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == turn.workflow_run_id,
            RentalWorkflowToolRun.task_id == task.id,
            RentalWorkflowToolRun.tool_name.in_(("journey.plan", "preferences.propose")),
            RentalWorkflowToolRun.status == "succeeded",
        ).order_by(RentalWorkflowToolRun.created_at.desc()))
        reset_seen = False
        for observation in observations:
            if (observation.result or {}).get("context_reset"):
                reset_seen = True
                break
            raw = (observation.result or {}).get("journey_input")
            if raw is not None:
                journey = JourneyState.model_validate(raw)
                break
        if journey is not None or reset_seen:
            break
    current = service._state(task)
    identity = state_identity(current)
    discovery_history = []
    for turn in selected:
        if (not turn.response_payload.get("conversation_agent", {}).get("final_answer_valid")
                or discovery_identity(PreferenceState.model_validate(turn.preference_state)) != discovery_identity(current)):
            continue
        grouped = {}
        projection = (turn.response_payload.get("search_result") or {}).get("projection") or {}
        for tool in session.scalars(select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == turn.workflow_run_id,
                RentalWorkflowToolRun.task_id == task.id,
                RentalWorkflowToolRun.tool_name.in_(("listings.search", "listings.detail")),
                RentalWorkflowToolRun.status == "succeeded")):
            result = tool.result or {}
            catalog = result.get("catalog_revision") or projection.get("catalog_revision")
            if catalog:
                rows = [*result.get("listings", []), *result.get("exploration_candidates", [])]
                if result.get('listing'):
                    rows.append(result['listing'])
                grouped.setdefault(catalog, []).extend(row["listing_id"] for row in rows)
        for catalog, ids in grouped.items():
            discovery_history.append(DiscoveryHistory(preference_identity=discovery_identity(current),
                catalog_revision=catalog, detailed_listing_ids=tuple(dict.fromkeys(ids))[:256]))
    history = []
    for turn in selected:
        if not turn.response_payload.get("conversation_agent", {}).get("final_answer_valid"):
            continue
        previous_notes = turn.response_payload.get("conversation_agent", {}).get("notes", ())
        if {n["quote"] for n in previous_notes if n["status"] == "unverified"} != {n.quote for n in notes if n.status == "unverified"}:
            continue
        if state_identity(PreferenceState.model_validate(turn.preference_state)) != identity:
            continue
        groups = {}
        for tool in session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == turn.workflow_run_id,
            RentalWorkflowToolRun.task_id == task.id,
            RentalWorkflowToolRun.tool_name == "commute.compare",
            RentalWorkflowToolRun.status == "succeeded")):
            result = tool.result or {}
            for catalog, ids in completed_comparison_groups(result, task_id=task.id, identity=identity).items():
                groups.setdefault(catalog, []).extend(ids)
        for catalog, ids in groups.items():
            history.append(ComparisonHistory(preference_identity=identity,
                catalog_revision=catalog, listing_ids=tuple(dict.fromkeys(ids))[:96]))
    paused = proven_task_search_mode(session, user_id=user_id, task_id=task_id, epoch=epoch)
    if paused is None:
        paused = False
        # Read legacy explicit control without rewriting past turns. A prior
        # actual search supersedes an older pause; factual interruptions do not.
        from api.domain.rental_followthrough import explicit_save_only
        for turn in selected:
            if not turn.response_payload.get("conversation_agent", {}).get("final_answer_valid", False):
                continue
            if explicit_save_only(turn.user_message, turn.user_message):
                paused = True
                break
            # A source preview may carry search_result-shaped presentation
            # without performing discovery. Only an actual successful search
            # in this newer owned turn can supersede an older legacy pause.
            searched = session.scalar(select(RentalWorkflowToolRun.id).where(
                RentalWorkflowToolRun.run_id == turn.workflow_run_id,
                RentalWorkflowToolRun.task_id == task.id,
                RentalWorkflowToolRun.tool_name == "listings.search",
                RentalWorkflowToolRun.status == "succeeded").limit(1))
            if searched is not None:
                break
    from api.services.rental_active_goals import load_pending_work
    from api.services.rental_continuation import pending_rental_input
    retained_work = load_pending_work(session, user_id=user_id, task_id=task_id, epoch=epoch)
    from api.services.rental_execution_receipts import load_previous_execution_receipts
    receipts = load_previous_execution_receipts(session, task=task, state=current, epoch=epoch)
    return ConversationContext(previous_execution_receipts=receipts, pending_goal_refs=retained_work, search_paused=paused, pending_input=pending_rental_input(session, task, current), journey=journey, preferences=current, epoch_start_turn=epoch,
                               recent_dialogue=recent, notes=notes,
                               comparison_history=tuple(history[:12]),
                               discovery_history=tuple(discovery_history[:12]),
                               historical_candidate_refs=tuple(historical_refs.values()))
