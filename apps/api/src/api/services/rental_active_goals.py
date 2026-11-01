"""One owned active-goal read view over existing checkpoint/turn authority.

Current purpose and the preference writer remain current-message-only. Prior
quotes are resolved against their ORIGINAL turn, never rebound to a new span.
"""
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select

from api.domain.preference_identity import state_identity
from api.domain.preferences import PreferenceState
from api.domain.rental_owned_goals import (
    CurrentAnswerActivation,
    OwnedGoalContinuationRef,
    OwnedQuestionRef,
)
from api.domain.rental_progressive import RentalTaskGoal, RentalTaskState, task_goal_id
from api.domain.rental_readiness import (
    intake_reply,
    rental_input_assessment,
    requirement_answer_fields,
)
from api.domain.rental_selection import current_user_request_occurrence
from api.persistence.models import (
    RentalPreferenceTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
)

CONTINUABLE = {'source_browse', 'personal_comparison'}
QUESTION_SCHEMA = 'rental-delivered-intake-question-v1'
DESTINATION_QUESTION_SCHEMA = 'rental-delivered-input-question-v2'


@dataclass(frozen=True)
class ActiveGoalEntry:
    goal: RentalTaskGoal
    goal_id: str
    origin: OwnedGoalContinuationRef | None = None


def active_goal_entries(tools):
    state = getattr(tools, 'task_state', None)
    if state is None or state.purpose is None:
        return ()
    result = [ActiveGoalEntry(goal, task_goal_id(state, goal)) for goal in state.purpose.goals]
    resolved = getattr(tools, '_continued_goal_origins', {})
    if not state.search_paused and not getattr(tools, 'context_reset', False):
        from api.services.rental_task_lifecycle import digest
        for ref in state.continued_work:
            proof = ref.activation
            if (proof is None or ref.goal_id not in resolved
                    or (ref.owner_id, ref.task_id, ref.epoch) != (state.owner_id, state.task_id, state.epoch)
                    or (proof.run_id, proof.message_id, proof.epoch, proof.base_revision) != (
                        state.run_id, state.message_id, state.epoch, state.base_revision)
                    or proof.current_message_sha256 != digest(tools.message)
                    or proof.preference_identity != state_identity(tools.state)
                    or not any(node.tool_run_id == proof.need_tool_run_id
                        and node.tool == 'preferences.propose' and node.status == 'succeeded' for node in state.nodes)):
                continue
            result.append(ActiveGoalEntry(resolved[ref.goal_id], ref.goal_id, ref))
    return tuple(result)


def active_goals(tools):
    return tuple(entry.goal for entry in active_goal_entries(tools))


def _turn(session, task_id, run_id):
    return session.scalar(select(RentalPreferenceTurn).where(
        RentalPreferenceTurn.task_id == task_id, RentalPreferenceTurn.workflow_run_id == run_id))


def _origin(session, ref, *, owner_id, task_id, epoch):
    from api.services.rental_preferences import request_hash
    from api.services.rental_task_lifecycle import CHECKPOINT_EVENT, digest
    if (ref.owner_id, ref.task_id, ref.epoch) != (str(owner_id), str(task_id), epoch):
        raise ValueError('TASK.CONTINUATION_NOT_OWNED')
    run = session.get(RentalWorkflowRun, UUID(ref.run_id))
    turn = _turn(session, task_id, run.id) if run is not None else None
    checkpoint = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == UUID(ref.run_id), RentalWorkflowEvent.sequence == ref.checkpoint_sequence,
        RentalWorkflowEvent.event_type == CHECKPOINT_EVENT))
    if (run is None or run.task_id != task_id or run.status != 'completed' or turn is None
            or turn.sequence != ref.turn_sequence or turn.client_message_id != ref.message_id
            or run.client_message_id != ref.message_id or turn.request_hash != run.request_hash
            or request_hash(task_id=task_id, client_message_id=ref.message_id,
                base_revision=run.expected_preference_revision, message=turn.user_message) != run.request_hash
            or checkpoint is None or digest(checkpoint.payload) != ref.checkpoint_sha256):
        raise ValueError('TASK.CONTINUATION_NOT_OWNED')
    old = RentalTaskState.model_validate(checkpoint.payload['state'])
    if (old.version != 'rental-task-checkpoint-v2' or old.purpose is None
            or (old.owner_id, old.task_id, old.run_id, old.message_id, old.epoch, old.base_revision) != (
                str(owner_id), str(task_id), str(run.id), ref.message_id, epoch, run.expected_preference_revision)
            or ref.goal_index >= len(old.purpose.goals)):
        raise ValueError('TASK.CONTINUATION_NOT_OWNED')
    later_delivery = session.scalar(select(RentalWorkflowEvent.id).join(RentalWorkflowRun,
        RentalWorkflowRun.id == RentalWorkflowEvent.run_id).where(
        RentalWorkflowRun.task_id == task_id, RentalWorkflowRun.status == 'completed',
        RentalWorkflowEvent.event_type == 'agent.task_completion',
        RentalWorkflowEvent.payload['goals'].contains([{'goal_id': ref.goal_id, 'status': 'delivered'}])).limit(1))
    if later_delivery is not None:
        raise ValueError('TASK.CONTINUATION_ALREADY_DELIVERED')
    goal = old.purpose.goals[ref.goal_index]
    done = next((item for item in old.completion if item.goal_id == ref.goal_id), None)
    if (goal.kind not in CONTINUABLE or task_goal_id(old, goal) != ref.goal_id
            or done is None or done.status == 'delivered'
            or not current_user_request_occurrence(turn.user_message, goal.quote, goal.span,
                personal_execution=True)):
        raise ValueError('TASK.CONTINUATION_NOT_OWNED')
    return goal


def _question(session, ref, *, task_id, epoch, latest_run_id=None, original_kind=None):
    from api.services.rental_task_lifecycle import digest
    pointer = ref.question
    if pointer is None or latest_run_id is not None and pointer.run_id != str(latest_run_id):
        return None
    run_id = UUID(pointer.run_id)
    event = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == run_id, RentalWorkflowEvent.sequence == pointer.event_sequence,
        RentalWorkflowEvent.event_type == 'agent.rental_progressive_question'))
    turn = _turn(session, task_id, run_id)
    if event is None or turn is None or turn.sequence != pointer.turn_sequence:
        return None
    run = session.get(RentalWorkflowRun, run_id)
    from api.services.rental_preferences import request_hash
    if (run is None or run.task_id != task_id or run.status != 'completed'
            or run.client_message_id != turn.client_message_id or run.request_hash != turn.request_hash
            or request_hash(task_id=task_id, client_message_id=turn.client_message_id,
                base_revision=run.expected_preference_revision, message=turn.user_message) != run.request_hash):
        return None
    data = event.payload
    if (not isinstance(data, dict) or digest(data) != pointer.payload_sha256
            or data.get('schema') not in {QUESTION_SCHEMA, DESTINATION_QUESTION_SCHEMA} or data.get('epoch') != epoch
            or data.get('owner_id') != ref.owner_id or data.get('task_id') != ref.task_id
            or data.get('source_message_id') != turn.client_message_id
            or data.get('run_id') != str(run_id) or ref.goal_id not in data.get('goal_ids', ())
            or data.get('preference_revision') != turn.resulting_preference_revision
            or digest(turn.assistant_reply) != data.get('reply_sha256')):
        return None
    policy = rental_input_assessment(PreferenceState.model_validate(turn.preference_state),
        personal_comparison=original_kind == 'personal_comparison')
    requirement = policy.next_requirement
    if (requirement is None or (data.get('schema') == DESTINATION_QUESTION_SCHEMA and (
            original_kind != 'personal_comparison' or requirement.kind != 'destination'
            or data.get('requirement') != requirement.model_dump(mode='json')))
            or (data.get('schema') == QUESTION_SCHEMA and requirement.kind == 'destination')):
        return None
    fields = tuple(data.get('target_fields', ()))
    span, text = data.get('span'), data.get('text')
    if (fields != tuple(field.value for field in requirement.target_fields)
            or not isinstance(span, list) or len(span) != 2 or not all(type(n) is int for n in span)
            or not 0 <= span[0] < span[1] <= len(turn.assistant_reply)
            or turn.assistant_reply[slice(*span)] != text
            or text not in (intake_reply(policy, chinese=True), intake_reply(policy, chinese=False))):
        return None
    return requirement


def load_pending_work(session, *, user_id, task_id, epoch):
    """Latest retained ledger only: no scan resurrecting older partial goals."""
    from api.services.rental_task_lifecycle import CHECKPOINT_EVENT
    latest = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == task_id)
        .order_by(RentalPreferenceTurn.sequence.desc()).limit(1))
    if latest is None or latest.sequence < epoch:
        return ()
    checkpoint = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == latest.workflow_run_id,
        RentalWorkflowEvent.event_type == CHECKPOINT_EVENT)
        .order_by(RentalWorkflowEvent.sequence.desc()).limit(1))
    if checkpoint is None:
        return ()
    try:
        run = session.get(RentalWorkflowRun, latest.workflow_run_id)
        old = RentalTaskState.model_validate(checkpoint.payload['state'])
        if (run is None or run.status != 'completed' or run.task_id != task_id
                or old.run_id != str(run.id) or old.base_revision != run.expected_preference_revision
                or latest.request_hash != run.request_hash or old.version != 'rental-task-checkpoint-v2'
                or (old.owner_id, old.task_id, old.epoch, old.message_id) != (
                    str(user_id), str(task_id), epoch, latest.client_message_id)):
            return ()
        refs = []
        for ref in old.continued_work:
            _origin(session, ref, owner_id=user_id, task_id=task_id, epoch=epoch)
            refs.append(ref.model_copy(update={'activation': None}))
        return tuple(refs)
    except (ValueError, TypeError, KeyError, IndexError):
        return ()  # Unknown history is not silently upgraded into permission.


def hydrate_pending_work(session, tools, *, strict=False):
    resolved = {}
    for ref in tools.task_state.continued_work:
        try:
            original_goal = _origin(session, ref, owner_id=tools.user_id,
                task_id=tools.task_id, epoch=tools.task_state.epoch)
            if ref.activation is not None:
                from api.services.conversation_tools import model_state_view
                from api.services.rental_task_lifecycle import (
                    digest,
                    owned_observation_fields,
                )
                proof = ref.activation
                state = tools.task_state
                row = session.get(RentalWorkflowToolRun, UUID(proof.need_tool_run_id))
                if (row is None or str(row.run_id) != state.run_id or row.task_id != tools.task_id
                        or row.tool_name != 'preferences.propose' or row.status != 'succeeded'
                        or (proof.run_id, proof.message_id, proof.epoch, proof.base_revision) != (
                            state.run_id, state.message_id, state.epoch, state.base_revision)
                        or proof.current_message_sha256 != digest(tools.message)
                        or proof.preference_identity != state_identity(tools.state)
                        or row.result.get('preferences') != model_state_view(tools.state)):
                    raise ValueError('TASK.CONTINUATION_NOT_OWNED')
                owned_observation_fields(tools, row)
                requirement = _question(session, ref, task_id=tools.task_id, epoch=state.epoch,
                    original_kind=original_goal.kind)
                answered = _current_answer_fields(tools, requirement) if requirement is not None else ()
                if not answered or answered != proof.answered_fields:
                    raise ValueError('TASK.CONTINUATION_NOT_OWNED')
            resolved[ref.goal_id] = original_goal
        except (ValueError, TypeError, KeyError, IndexError):
            if strict:
                raise ValueError('TASK.CONTINUATION_NOT_OWNED') from None
    tools._continued_goal_origins = resolved
    # Rebuild nonexecuting clarification eligibility from the actual committed
    # current writer after a cold load, never from a copied historical quote.
    for node in tools.task_state.nodes:
        if node.tool == 'preferences.propose' and node.status == 'succeeded' and node.tool_run_id:
            row = session.get(RentalWorkflowToolRun, UUID(node.tool_run_id))
            if row is not None:
                activate_answered_pending_work(session, tools, row)


def _current_answer_fields(tools, requirement):
    state = tools.task_state
    if state.update_obligation is None or state.update_obligation.unresolved:
        return ()
    # Destination acknowledgements cannot stand in for an actual endpoint set.
    actions = {'set'} if requirement.kind == 'destination' else {'set', 'acknowledge'}
    accepted = {item.field for item in state.update_obligation.accepted if item.action in actions}
    values = {value.field.value for value in tools.state.values if value.source_message_id == tools.message_id}
    acknowledgements = {ack.field.value for ack in tools.state.consultation.acknowledgements
        if ack.source_message_id == tools.message_id and ack.status in {'flexible', 'declined'}}
    return requirement_answer_fields(requirement, accepted=accepted, current_values=values,
        current_acknowledgements=acknowledgements)


def activate_answered_pending_work(session, tools, tool):
    """After current writer success, never before understanding the new turn."""
    from api.services.conversation_tools import model_state_view
    from api.services.rental_task_lifecycle import digest
    state = tools.task_state
    if (state.version != 'rental-task-checkpoint-v2' or state.search_paused or tools.context_reset
            or state.purpose is None or {goal.kind for goal in state.purpose.goals} != {'needs'}
            or state.update_obligation is None or state.update_obligation.unresolved
            or tool.tool_name != 'preferences.propose' or tool.status != 'succeeded'
            or tool.result.get('preferences') != model_state_view(tools.state)):
        return
    from api.services.rental_task_lifecycle import owned_observation_fields
    owned_observation_fields(tools, tool)
    accepted = {item.field for item in state.update_obligation.accepted if item.action in {'set', 'acknowledge'}}
    if not accepted:
        return
    latest = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == tools.task_id)
        .order_by(RentalPreferenceTurn.sequence.desc()).limit(1))
    if latest is None:
        return
    refs = []
    question_ids = []
    for ref in state.continued_work:
        origin = getattr(tools, '_continued_goal_origins', {}).get(ref.goal_id)
        requirement = _question(session, ref, task_id=tools.task_id, epoch=state.epoch,
            latest_run_id=latest.workflow_run_id, original_kind=origin.kind) if origin is not None else None
        fields = _current_answer_fields(tools, requirement) if requirement is not None else ()
        if requirement is not None:
            question_ids.append(ref.goal_id)
        if fields:
            proof = CurrentAnswerActivation(run_id=state.run_id, message_id=state.message_id,
                epoch=state.epoch, base_revision=state.base_revision,
                current_message_sha256=digest(tools.message), need_tool_run_id=str(tool.id),
                preference_identity=state_identity(tools.state), answered_fields=fields)
            ref = ref.model_copy(update={'activation': proof})
        refs.append(ref)
    tools.task_state = state.model_copy(update={'continued_work': tuple(refs)})
    tools._pending_intake_rollover = (state.run_id, state.message_id, state_identity(tools.state),
        str(tool.id), tuple(question_ids))


def pending_intake_question_ids(tools):
    """Clarification only; this view never expands active execution goals."""
    state = tools.task_state
    marker = getattr(tools, '_pending_intake_rollover', None)
    if (marker is None or state.search_paused or tools.context_reset or state.purpose is None
            or {goal.kind for goal in state.purpose.goals} != {'needs'}
            or state.update_obligation is None or state.update_obligation.unresolved
            or marker[:3] != (state.run_id, state.message_id, state_identity(tools.state))
            or not any(node.tool_run_id == marker[3] and node.tool == 'preferences.propose'
                and node.status == 'succeeded' for node in state.nodes)):
        return ()
    return tuple(goal_id for goal_id in marker[4]
        if goal_id in getattr(tools, '_continued_goal_origins', {}))


def persist_pending_work(session, workflows, run, tools, answer, response, origin_checkpoint):
    """Same final TX as actual reply: retain refs and exact canonical question."""
    from api.services.rental_task_lifecycle import checkpoint, digest
    state = tools.task_state
    if state.version != 'rental-task-checkpoint-v2':
        return
    if tools.context_reset:
        tools.task_state = state.model_copy(update={'continued_work': ()})
        checkpoint(session, workflows, run, tools, reason='retained_work_reset')
        return
    done = {item.goal_id for item in state.completion if item.status == 'delivered'}
    refs = {ref.goal_id: ref for ref in state.continued_work if ref.goal_id not in done}
    entries = active_goal_entries(tools)
    for index, entry in enumerate(entries):
        if entry.origin is None and entry.goal.kind in CONTINUABLE and entry.goal_id not in done:
            refs[entry.goal_id] = OwnedGoalContinuationRef(owner_id=state.owner_id,
                task_id=state.task_id, epoch=state.epoch, run_id=state.run_id,
                message_id=state.message_id, turn_sequence=response['turn_sequence'],
                checkpoint_sequence=origin_checkpoint.sequence,
                checkpoint_sha256=digest(origin_checkpoint.payload), goal_index=index,
                goal_id=entry.goal_id)
    from api.services.rental_completion import readiness
    policy = readiness(tools)
    candidate = getattr(tools, '_canonical_intake_delivery', None)
    question_ids = tuple(dict.fromkeys((*(entry.goal_id for entry in entries
        if entry.goal.kind in CONTINUABLE and entry.goal_id in refs),
        *(goal_id for goal_id in pending_intake_question_ids(tools) if goal_id in refs))))
    if candidate is not None and candidate[0].kind == 'destination':
        origins = {entry.goal_id: entry.goal for entry in entries}
        origins.update(getattr(tools, '_continued_goal_origins', {}))
        question_ids = tuple(key for key in question_ids if key in origins and origins[key].kind == 'personal_comparison')
    if (candidate is not None and policy.next_requirement is not None and candidate[0] == policy.next_requirement
            and question_ids and response['reply'] == answer.reply
            and answer.reply[candidate[2]:candidate[2] + len(candidate[1])] == candidate[1]):
        text = candidate[1]; start = candidate[2]
        payload = {'schema': DESTINATION_QUESTION_SCHEMA if candidate[0].kind == 'destination' else QUESTION_SCHEMA, 'owner_id': state.owner_id, 'task_id': state.task_id,
            'run_id': state.run_id, 'source_message_id': state.message_id, 'epoch': state.epoch,
            'topic': 'required_intake:' + (candidate[0].kind if candidate[0].kind == 'destination' else candidate[0].target_fields[0].value),
            'signature': digest(((candidate[0].model_dump(mode='json') if candidate[0].kind == 'destination'
                else candidate[0].target_fields[0].value), *candidate[1:])),
            'goal_ids': list(question_ids), 'target_fields': [field.value for field in candidate[0].target_fields], 'text': text,
            'span': [start, start + len(text)], 'reply_sha256': digest(answer.reply),
            'preference_revision': response['preference_revision'], 'execution_authorized': False,
            'candidate_count': 0, 'source_references': [], 'matching_completed': False}
        if candidate[0].kind == 'destination':
            payload['requirement'] = candidate[0].model_dump(mode='json')
        event = workflows.append_event(run, 'agent.rental_progressive_question', payload)
        pointer = OwnedQuestionRef(run_id=state.run_id, turn_sequence=response['turn_sequence'],
            event_sequence=event.sequence, payload_sha256=digest(payload))
        for key in question_ids:
            refs[key] = refs[key].model_copy(update={'question': pointer})
    tools.task_state = state.model_copy(update={'continued_work': tuple(refs.values())[:8]})
    checkpoint(session, workflows, run, tools, reason='retained_work_after_delivery')
