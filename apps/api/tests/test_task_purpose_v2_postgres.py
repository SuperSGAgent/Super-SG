"""Actual JSONB/owner/workflow codec boundary, not lifecycle or business qualification."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_owner_listing_postgres import case as owner_case
from test_owner_listing_postgres import engine as owner_engine
from test_task_purpose_v2_binding import owned, proposal
from test_task_purpose_v2_transport import MESSAGE, sample

from api.domain.preferences import PreferenceState
from api.domain.rental_progressive import RentalTaskState
from api.llm.contracts import GenerationResult, GenerationUsage, LLMRuntimeError
from api.persistence.models import RentalWorkflowEvent, RentalWorkflowRun, UserTask
from api.services.conversation_transport import (
    TASK_CONTEXT_VERSION_V2,
    TaskUnderstandingV2,
    json_step,
    rejected_understanding_targets,
)
from api.services.workflows import RentalWorkflowService

engine = owner_engine
case = owner_case


@pytest.mark.parametrize('invalid', [False, True])
def test_actual_owned_jsonb_preserves_v2_binding_targets_usage_and_v1_bytes(case, invalid):
    task_id, message_id = uuid4(), uuid4().hex
    body = sample()
    if invalid:
        body['task_context'] = proposal('原文中没有这句', 'needs')
    generated = GenerationResult(content=json.dumps(body, ensure_ascii=False), model='fixture-no-network',
        usage=GenerationUsage(input_tokens=31, output_tokens=42, total_tokens=73))
    with Session(case.engine) as session, session.begin():
        session.add(UserTask(id=task_id, user_id=case.owner, task_type='find_home', status='active', title='Codec only',
            state={}, revision=1, preference_state=PreferenceState().model_dump(mode='json'), preference_revision=0,
            conversation_turn_sequence=0))
        session.flush()
        workflows = RentalWorkflowService(session)
        run = workflows.start(user_id=case.owner, task_id=task_id, client_message_id=message_id,
            request_hash='a'*64, expected_preference_revision=0, release_id=None, max_tool_calls=4,
            time_budget_ms=40000, lease_owner='codec-unit', lease_seconds=60).run
        run_id, deadline = run.id, run.deadline_at
        state = RentalTaskState(version='rental-task-checkpoint-v2', owner_id=case.owner, task_id=str(task_id),
            run_id=str(run.id), message_id=message_id, epoch=0, base_revision=0).reserve_model()
        value = TaskUnderstandingV2.model_validate(body)
        if invalid:
            with pytest.raises(LLMRuntimeError) as error:
                json_step(SimpleNamespace(value=value, generation=generated), message=MESSAGE,
                    task_context=TASK_CONTEXT_VERSION_V2, preference_state=PreferenceState())
            state = state.request_update_targets(rejected_understanding_targets(error.value.generation))
            state = state.set_execution_blockers(('TASK.PURPOSE_QUOTE_NOT_FOUND',))
            assert state.purpose is None
        else:
            decoded = json_step(SimpleNamespace(value=value, generation=generated), message=MESSAGE,
                task_context=TASK_CONTEXT_VERSION_V2, preference_state=PreferenceState())
            state = state.accept_purpose(decoded.purpose, message=MESSAGE, owned_ids=(), owned_context=owned(state))
            state = state.request_actions(decoded.calls)
            assert len(state.purpose.goals) == 2 and len(state.proposed_actions) == 1
        state = state.model_copy(update={'model_inflight': False, 'total_tokens': generated.usage.total_tokens})
        workflows.record_model_result(run, model=generated.model, fallback_used=False,
            usage={'input_tokens': 31, 'output_tokens': 42, 'total_tokens': 73})
        legacy_payload = RentalTaskState(owner_id=case.owner, task_id=str(task_id), run_id=str(run.id),
            message_id=message_id, epoch=0, base_revision=0).model_dump(mode='json',
                exclude={'proposed_actions', 'execution_blockers'})
        legacy = json.dumps(legacy_payload)  # exact pre-v2 schema shape, not an upgraded dump
        workflows.append_event(run, 'test.task_purpose_v2_codec', {'state': state.model_dump(mode='json'),
            'legacy_raw_bytes': legacy, 'visible_proposal': body, 'known_usage': 73})
    with Session(case.engine) as session:
        bound_run = session.scalar(select(RentalWorkflowRun).join(UserTask).where(
            RentalWorkflowRun.id == run_id, UserTask.id == task_id, UserTask.user_id == case.owner))
        assert bound_run is not None and bound_run.tool_calls_used == 0 and bound_run.deadline_at == deadline
        assert session.scalar(select(RentalWorkflowRun).join(UserTask).where(
            RentalWorkflowRun.id == run_id, UserTask.user_id == 'foreign-owner')) is None
        event = session.scalar(select(RentalWorkflowEvent).where(RentalWorkflowEvent.run_id == run_id,
            RentalWorkflowEvent.event_type == 'test.task_purpose_v2_codec'))
        before = json.dumps(event.payload, sort_keys=True)
        restored = RentalTaskState.model_validate(event.payload['state'])
        assert restored == state and restored.model_calls == 1 and restored.total_tokens == 73
        assert restored.nodes == ()
        if invalid:
            assert {t.field for t in restored.update_obligation.unresolved} >= {'household.occupants', 'budget.max_monthly_sgd'}
            assert restored.execution_blockers and restored.proposed_actions == ()
        else:
            assert len(restored.proposed_actions) == 1 and restored.purpose.version == TASK_CONTEXT_VERSION_V2
        assert RentalTaskState.model_validate_json(event.payload['legacy_raw_bytes']).version == 'rental-task-checkpoint-v1'
        assert event.payload['legacy_raw_bytes'] == legacy
        assert json.dumps(event.payload, sort_keys=True) == before
        assert session.get(UserTask, task_id).preference_state == PreferenceState().model_dump(mode='json')
