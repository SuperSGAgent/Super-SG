"""One owned, answer-only repair; never a second planner or evidence source."""
import json
from dataclasses import asdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from api.domain.conversation_agent import AgentStep

VERSION = 'rental-factual-presentation-review-v1'
REVIEWABLE = {'ANSWER.MONTHLY_PRICE_NOT_SOURCE_GROUNDED'}


def reviewed_factual_delivered(tools):
    from api.services.rental_active_goals import active_goal_entries
    expected = {entry.goal_id for entry in active_goal_entries(tools) if entry.goal.kind == 'factual'}
    delivered = {item.goal_id for item in tools.task_state.completion if item.status == 'delivered'}
    return bool(expected) and expected <= delivered


class TaskFactualAnswerV2(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reply: str = Field(min_length=1, max_length=6000)
    intent: Literal['advise', 'ask'] = 'advise'


def _source_free(answer):
    return (answer.action == 'answer' and not answer.calls and not answer.listing_ids
        and not answer.citations and not answer.travel_references
        and not answer.itinerary_references and not answer.route_plans)


def _current_factual(tools, proof):
    from api.services.rental_presentation import presentation_plan
    from api.services.rental_task_lifecycle import effect_policy
    state = tools.task_state
    obligation = state.update_obligation
    current = (getattr(tools, 'task_protocol', None) == 'rental-task-context-v2'
        and state.version == 'rental-task-checkpoint-v2'
        and state.purpose is not None and bool(state.purpose.goals))
    # Mixed delivery has already isolated and rejected the factual component.
    # Existing housing work is immutable execution history, not review authority.
    if (current and presentation_plan(tools).mixed_factual
            and isinstance(proof, dict) and proof.get('factual_component_rejection')):
        return (isinstance(proof, dict)
            and isinstance(proof.get('factual_component_rejection'), dict)
            and proof.get('delivery_rejection') is None)
    return (current and effect_policy(tools).communication_only
        and not state.nodes and not state.proposed_actions
        and not state.unresolved_goal_obligations
        and not (obligation and (obligation.unresolved or obligation.accepted)))


def _binding(tools):
    from api.services.rental_task_lifecycle import digest, task_correction_binding
    # Keep non-executable historical work, but fence it rather than activating it.
    state = tools.task_state.model_dump(mode='json', exclude={
        'model_calls', 'model_inflight', 'model_token_reservation', 'total_tokens',
        'state_revision', 'completion', 'factual_review_attempted'})
    return {'owned': asdict(task_correction_binding(tools)), 'execution': digest(state)}


def _rejection_code(proof):
    rejection = (proof.get('delivery_rejection') or proof.get('factual_component_rejection')) if isinstance(proof, dict) else None
    return rejection.get('code') if isinstance(rejection, dict) else None


def prepare_factual_review(tools, draft, proof):
    state = tools.task_state
    code = _rejection_code(proof)
    if (state.factual_review_attempted or state.model_inflight or state.model_token_reservation
            or draft is None or not _source_free(draft) or not _current_factual(tools, proof)
            or not isinstance(code, str) or code not in REVIEWABLE):
        return None
    return {'version': VERSION, 'binding': _binding(tools),
        'draft': draft.model_dump(mode='json'), 'code': code,
        'first_completion': proof, 'model_calls_before_review': state.model_calls}


def validate_review_context(tools, record):
    keys = {'version', 'binding', 'draft', 'code', 'first_completion', 'model_calls_before_review'}
    if (not isinstance(record, dict) or set(record) != keys
            or record['version'] != VERSION or not isinstance(record['code'], str)
            or record['code'] not in REVIEWABLE
            or not isinstance(record['first_completion'], dict)
            or _rejection_code(record['first_completion']) != record['code']
            or type(record['model_calls_before_review']) is not int
            or record['model_calls_before_review'] < 1
            or not tools.task_state.factual_review_attempted
            or not _current_factual(tools, record['first_completion']) or record['binding'] != _binding(tools)
            or not _source_free(AgentStep.model_validate(record['draft']))):
        raise ValueError('TASK.FACTUAL_REVIEW_CHECKPOINT_INVALID')
    return record


def restore_factual_review(tools, record):
    if not tools.task_state.factual_review_attempted:
        if record is not None:
            raise ValueError('TASK.FACTUAL_REVIEW_CHECKPOINT_INVALID')
        return
    tools._factual_review_record = validate_review_context(tools, record)


def review_wire_value(generation, *, native):
    raw = json.loads(generation.content)
    if native:
        calls = raw.get('tool_calls') if isinstance(raw, dict) else None
        if (not isinstance(calls, list) or len(calls) != 1 or not isinstance(calls[0], dict)
                or not isinstance(calls[0].get('function'), dict)
                or calls[0]['function'].get('name') != 'respond'
                or not isinstance(calls[0]['function'].get('arguments'), str)):
            raise ValueError('TASK.FACTUAL_REVIEW_NOT_ANSWER_ONLY')
        raw = json.loads(calls[0]['function']['arguments'])
    # Inspect raw keys before any coercion/defaults; even null/empty control,
    # need, source or tool fields are not part of this presentation contract.
    if not isinstance(raw, dict) or not set(raw) <= {'reply', 'intent'}:
        raise ValueError('TASK.FACTUAL_REVIEW_NOT_ANSWER_ONLY')
    return TaskFactualAnswerV2.model_validate(raw)
