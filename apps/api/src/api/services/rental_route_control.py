"""Existing workflow-event proof chain for restrictive route instructions."""
from sqlalchemy import select

from api.domain.rental_route_work import route_controls
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask

EVENT = 'assistance.route_work'
SCHEMA = 'rental-route-restriction-proof-v1'


def _proofs(message):
    return [{'action': p.action, 'turn_only': p.turn_only, 'span': list(p.span)}
        for p in route_controls(message)]


def load_route_reports(session, *, user_id, task_id, epoch):
    from api.services.rental_preferences import request_hash
    rows = session.execute(select(RentalWorkflowEvent, RentalWorkflowRun).join(
        RentalWorkflowRun, RentalWorkflowEvent.run_id == RentalWorkflowRun.id).join(
        UserTask, UserTask.id == RentalWorkflowRun.task_id).where(
            UserTask.user_id == user_id,
            RentalWorkflowRun.task_id == task_id, RentalWorkflowEvent.event_type == EVENT)
        .order_by(RentalWorkflowRun.created_at, RentalWorkflowEvent.sequence)).all()
    reports = []
    for event, run in rows:
        data = event.payload
        if not isinstance(data, dict):
            continue
        message = data.get('message')
        effective_epoch = (run.response_payload.get('conversation_agent') or {}).get(
            'context_epoch_start_turn', data.get('epoch'))
        if (data.get('schema') != SCHEMA or effective_epoch != epoch
                or data.get('owner_id') != str(user_id) or data.get('task_id') != str(task_id)
                or data.get('run_id') != str(run.id) or data.get('message_id') != run.client_message_id
                or data.get('base_revision') != run.expected_preference_revision
                or not isinstance(message, str) or data.get('proofs') != _proofs(message)
                or not data.get('proofs') or data.get('request_hash') != run.request_hash
                or request_hash(task_id=task_id, client_message_id=run.client_message_id,
                    base_revision=run.expected_preference_revision, message=message) != run.request_hash):
            continue
        reports.append((str(run.id), message))
    return tuple(reports)


def prepare_route_control(session, workflows, run, tools):
    """Called under the existing owned-task/run lock before a model request."""
    if tools.task_protocol != 'rental-task-context-v2':
        return
    state = tools.task_state
    proofs = _proofs(tools.message)
    existing = session.scalar(select(RentalWorkflowEvent).where(
        RentalWorkflowEvent.run_id == run.id, RentalWorkflowEvent.event_type == EVENT))
    if proofs and existing is None:
        workflows.append_event(run, EVENT, {'schema': SCHEMA, 'owner_id': str(tools.user_id),
            'task_id': str(tools.task_id), 'run_id': str(run.id), 'message_id': tools.message_id,
            'base_revision': run.expected_preference_revision, 'epoch': state.epoch,
            'request_hash': run.request_hash, 'message': tools.message, 'proofs': proofs})
        session.flush()
    prior = load_route_reports(session, user_id=tools.user_id, task_id=tools.task_id, epoch=state.epoch)
    # Current instruction occurs once, including a reclaimed interrupted run.
    tools.route_control_reports = tuple(message for rid, message in prior if rid != str(run.id)) + (tools.message,)
