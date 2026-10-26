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
    RentalWorkflowToolRun,
)
from api.services.rental_preferences import RentalPreferenceService


def load_conversation_context(session, *, user_id, task_id):
    service = RentalPreferenceService(session)
    task = service._owned_task(user_id, task_id)
    turns = list(session.scalars(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id == task.id,
    ).order_by(RentalPreferenceTurn.sequence.desc()).limit(12)))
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
        recommendation = turn.response_payload.get("recommendation") or {}
        rows = (recommendation.get("search_result") or {}).get("listings", [])
        selected_ids = set((recommendation.get("advisor") or {}).get("candidate_ids", []))
        # Preserve selected sources across the epoch, not the first five rows
        # of only the latest batch. This grants revalidation, not current facts.
        selected_rows = [row for row in rows if row["listing_id"] in selected_ids]
        for row in [*selected_rows, *rows[:5]]:
            if row["listing_id"] not in historical_refs and len(historical_refs) < 32:
                historical_refs[row["listing_id"]] = {"listing_id": row["listing_id"],
                    "previously_selected": "true" if row["listing_id"] in selected_ids else "false",
                    "title": (row.get("title") or "")[:200], "authority": "historical_reference_not_current_fact"}
            elif row["listing_id"] in historical_refs and row["listing_id"] in selected_ids:
                historical_refs[row["listing_id"]]["previously_selected"] = "true"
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
            for child in result.get("route_observations", []):
                binding = child.get("binding", {})
                # Failed address queries may never reach a property binding.
                # The enclosing registered tool is already task-owned; its
                # explicit state/catalog fence still proves attempted work.
                catalog = binding.get("catalog_revision") or result.get("catalog_revision")
                owned = binding.get("task_id") == str(task.id) or (not binding and result.get("preference_identity") == identity)
                listing_id = binding.get("listing_id") or child.get("listing", {}).get("listing_id")
                if catalog and owned and listing_id and child.get("preference_identity") == identity:
                    groups.setdefault(catalog, []).append(listing_id)
        for catalog, ids in groups.items():
            history.append(ComparisonHistory(preference_identity=identity,
                catalog_revision=catalog, listing_ids=tuple(dict.fromkeys(ids))[:96]))
    paused = False
    selected_ids = [t.workflow_run_id for t in selected]
    mode = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id.in_(selected_ids),
        RentalWorkflowEvent.event_type=="assistance.search_mode").order_by(RentalWorkflowEvent.created_at.desc()).limit(1))
    if mode is not None:
        paused = mode.payload.get("paused", False)
    else:
        # Read legacy explicit control without rewriting past turns. A prior
        # actual search supersedes an older pause; factual interruptions do not.
        from api.domain.rental_followthrough import explicit_save_only
        for turn in selected:
            if not turn.response_payload.get("conversation_agent", {}).get("final_answer_valid", False):
                continue
            if turn.response_payload.get("search_result") is not None:
                break
            if explicit_save_only(turn.user_message, turn.user_message):
                paused = True
                break
    from api.services.rental_continuation import pending_rental_input
    return ConversationContext(search_paused=paused, pending_input=pending_rental_input(session, task, current), journey=journey, preferences=current, epoch_start_turn=epoch,
                               recent_dialogue=recent, notes=notes,
                               comparison_history=tuple(history[:12]),
                               discovery_history=tuple(discovery_history[:12]),
                               historical_candidate_refs=tuple(historical_refs.values()))
