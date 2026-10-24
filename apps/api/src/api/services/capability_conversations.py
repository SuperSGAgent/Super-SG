"""Owned non-rental turns using the same durable workflow and model budget core."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from sqlalchemy import select, true

from api.commute.providers import RouteProviderError
from api.config import settings
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.llm.releases import conversation_time_budget_ms, resolve_agent_release_plan
from api.persistence.models import (
    CapabilityTaskState,
    CapabilityTurn,
    RentalWorkflowEvent,
    RentalWorkflowRun,
    RentalWorkflowToolRun,
    UserTask,
)
from api.platform.model_loop import TurnBudget, run_model_loop
from api.platform.workflow_contracts import (
    WorkflowConflictError,
    WorkflowError,
    WorkflowPhase,
)
from api.platform.workflows import DurableWorkflowService, WorkflowModels
from api.security.auth import permissions_for


class CapabilityConflict(ValueError):
    pass


def _workflows(session, module):
    return DurableWorkflowService(session,
        models=WorkflowModels(RentalWorkflowRun, RentalWorkflowToolRun, RentalWorkflowEvent, UserTask),
        validate_tool=module.tools.validate, exclusive_filter=lambda *args: true(),
        current_revision=lambda task: (session.get(CapabilityTaskState, task.id).revision
                                      if session.get(CapabilityTaskState, task.id) else 0))


def capability_fence(session, user_id, task_id, revision, module, *, lock=False):
    query = select(UserTask).where(UserTask.id == task_id, UserTask.user_id == user_id)
    task = session.scalar(query.with_for_update() if lock else query, execution_options={"populate_existing": True})
    if task is None:
        raise LookupError("USER_TASK.NOT_FOUND")
    if task.status != "active" or task.task_type not in module.task_types:
        raise CapabilityConflict("CAPABILITY.TASK_NOT_ACTIVE_OR_WRONG_MODULE")
    query = select(CapabilityTaskState).where(CapabilityTaskState.task_id == task_id)
    state = session.scalar(query.with_for_update() if lock else query, execution_options={"populate_existing": True})
    if state and (state.module != module.name or state.version != 1):
        raise CapabilityConflict("CAPABILITY.STATE_VERSION_UNSUPPORTED")
    if (state.revision if state else 0) != revision:
        raise CapabilityConflict("CAPABILITY.REVISION_CONFLICT")
    return task, state


def run_capability_conversation(*, session_factory, runtime_class, principal, task_id, request, module,
                                address_provider=None, route_provider=None):
    """Only a valid final answer atomically commits staged domain state/history."""
    started_at = perf_counter()
    user_id = principal.subject
    digest = hashlib.sha256(json.dumps(request.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
    lease_owner = "capability:" + uuid4().hex
    with session_factory.begin() as session:
        # Ownership is checked before replay lookup or any model/provider call.
        task = session.scalar(select(UserTask).where(UserTask.id == task_id, UserTask.user_id == user_id).with_for_update())
        if task is None:
            raise LookupError("USER_TASK.NOT_FOUND")
        if task.task_type not in module.task_types or task.status != "active":
            raise CapabilityConflict("CAPABILITY.TASK_NOT_ACTIVE_OR_WRONG_MODULE")
        prior = session.scalar(select(CapabilityTurn).where(CapabilityTurn.task_id == task_id,
            CapabilityTurn.client_message_id == request.client_message_id))
        if prior:
            if prior.request_hash != digest:
                raise CapabilityConflict("CAPABILITY.MESSAGE_ID_REUSED")
            return {**prior.response, "replayed": True}
        task, state = capability_fence(session, user_id, task_id, request.base_revision, module, lock=True)
        selection = resolve_agent_release_plan(session, user_id=user_id, task_id=task_id)
        release = selection.served
        if getattr(selection, "rollout_id", None) is not None:
            raise CapabilityConflict("CAPABILITY.ROLLOUT_NOT_QUALIFIED")
        if module.name not in release.policy.get("enabled_capabilities", ()):
            raise CapabilityConflict("CAPABILITY.NOT_ADMITTED_BY_RELEASE")
        if module.adapter_factory is None:
            raise CapabilityConflict("CAPABILITY.ADAPTER_MISSING")
        payload = state.payload if state else module.state_model().model_dump(mode="json")
        turns = session.scalars(select(CapabilityTurn).where(CapabilityTurn.task_id == task_id)
            .order_by(CapabilityTurn.sequence.desc()).limit(8)).all()
        history = [message for turn in reversed(turns) for message in (
            {"role": "user", "content": turn.user_message},
            {"role": "assistant", "content": turn.assistant_reply})]
        workflows = _workflows(session, module)
        started = workflows.start(user_id=user_id, task_id=task_id,
            client_message_id=request.client_message_id, request_hash=digest,
            expected_preference_revision=request.base_revision, release_id=release.id,
            max_tool_calls=int(release.policy.get("max_tool_calls_per_turn") or 4),
            time_budget_ms=conversation_time_budget_ms(release, default_ms=settings.WORKFLOW_TIME_BUDGET_MS,
                                                       lease_seconds=settings.WORKFLOW_LEASE_SECONDS),
            lease_owner=lease_owner, lease_seconds=settings.WORKFLOW_LEASE_SECONDS, exclusive_task_turn=True)
        run_id = started.run.id
        if started.run.status == "completed" and started.run.response_payload:
            return {**started.run.response_payload, "replayed": True}
        workflows.transition(started.run, WorkflowPhase.VALIDATING, reason=module.name + ":" + module.version)
        workflows.append_event(started.run, "agent.started", {"module": module.name,
            "module_version": module.version, "current_user_message": request.message,
            "structured_output": release.policy.get("capability_structured_output", "json_object"),
            "client_message_id": request.client_message_id})
        configured_calls = max(1, min(settings.RENTAL_AGENT_MAX_MODEL_CALLS, 6))
        admitted_calls = int(release.policy.get("conversation_max_calls_per_turn") or
            (release.policy.get("max_calls_per_turn", 1) if release.managed else configured_calls))
        budget = TurnBudget(started.run.deadline_at, min(configured_calls, admitted_calls),
                            started.run.max_tool_calls, settings.RENTAL_AGENT_MAX_TOTAL_TOKENS)
        adapter = module.adapter_factory(state=payload, message=request.message, history=history)

    def owned_run(session):
        workflows = _workflows(session, module)
        run = workflows.owned_run(user_id=user_id, run_id=run_id, lock=True)
        if run.status != "running" or run.lease_owner != lease_owner or run.lease_expires_at <= datetime.now(UTC):
            raise WorkflowConflictError("workflow lease changed")
        return workflows, run

    def record_event(kind, data):
        with session_factory.begin() as session:
            workflows, run = owned_run(session)
            workflows.append_event(run, kind, data)

    def state_fence(session, owner, task, revision):
        return capability_fence(session, owner, task, revision, module)

    def invoke(call, index):
        name = call.tool
        source = f"source-{index}"
        try:
            name, parameters = adapter.parameters(call)
            with session_factory.begin() as session:
                workflows, run = owned_run(session)
                capability_fence(session, user_id, task_id, request.base_revision, module)
                tool = workflows.authorize_tool(run, tool_name=name, proposal_id=source,
                    parameters=parameters, permissions=permissions_for(principal),
                    expected_preference_revision=request.base_revision)
                tool_id = tool.id
            try:
                with session_factory() as session:
                    result = adapter.execute(call, parameters, session=session,
                        user_id=user_id, task_id=task_id, revision=request.base_revision,
                        state_fence=state_fence,
                        address_provider=address_provider or OneMapAddressProvider(token=settings.ONEMAP_ROUTE_TOKEN, timeout_seconds=0.8),
                        route_provider=route_provider)
            except (ValueError, AddressProviderError, RouteProviderError) as exc:
                with session_factory.begin() as session:
                    workflows, run = owned_run(session)
                    workflows.fail_sync_tool(run, session.get(RentalWorkflowToolRun, tool_id), code=getattr(exc, "code", str(exc)))
                failure = {"source_id": source, "status": "failed", "code": getattr(exc, "code", str(exc)),
                           "instruction": "No successful source; do not invent a result."}
                if hasattr(adapter, "record_failure"):
                    adapter.record_failure(source, failure)
                return failure
            with session_factory.begin() as session:
                workflows, run = owned_run(session)
                capability_fence(session, user_id, task_id, request.base_revision, module)
                workflows.succeed_sync_tool(run, session.get(RentalWorkflowToolRun, tool_id),
                    result=result, result_preference_revision=request.base_revision)
            adapter.record(source, result)
            return {"source_id": source, "tool": name, **result}
        except (ValueError, WorkflowError) as exc:
            record_event("agent.tool_rejected", {"tool": name, "code": str(exc)})
            return {"tool_error": str(exc), "instruction": "No state committed; correct within remaining budget."}

    adapter.invoke = invoke
    try:
        outcome = run_model_loop(runtime=runtime_class(replace(release, fallback=None)), module=module,
                                  adapter=adapter, budget=budget, record_event=record_event)
        with session_factory.begin() as session:
            workflows, run = owned_run(session)
            task, state = capability_fence(session, user_id, task_id, request.base_revision, module, lock=True)
            workflows.append_event(run, "agent.timings", {"phases": outcome.phases,
                "module": module.name, "model_calls": budget.model_calls,
                "tool_calls": budget.tool_calls, "total_tokens": budget.total_tokens,
                "elapsed_before_final_commit_ms": round((perf_counter() - started_at) * 1000, 3)})
            if outcome.answer is None:
                # Keep the failed dialogue report, NOT staged business state.
                # A later refinement can reuse literal endpoints from history.
                response = {"reply": "这轮未完成，原有条件保留，请稍后继续。", "final_answer_valid": False,
                            "module": module.name, "revision": request.base_revision, "state": payload,
                            "errors": outcome.errors, "workflow_run_id": str(run_id), "replayed": False}
                task.conversation_turn_sequence += 1
                task.revision += 1
                task.last_activity_at = datetime.now(UTC)
                session.add(CapabilityTurn(task_id=task_id, module=module.name,
                    client_message_id=request.client_message_id, request_hash=digest,
                    sequence=task.conversation_turn_sequence, user_message=request.message,
                    assistant_reply=response["reply"], response=response))
                run.response_payload = response
                run.resulting_preference_revision = request.base_revision
                workflows.fail_run(run, code="AGENT.CONVERSATION_INCOMPLETE", retryable=True)
                return response
            if hasattr(adapter, "validate_commit"):
                try:
                    adapter.validate_commit(session=session, user_id=user_id)
                except ValueError as exc:
                    raise CapabilityConflict(str(exc)) from exc
            current = adapter.state.model_dump(mode="json")
            if state is None:
                state = CapabilityTaskState(task_id=task_id, module=module.name, version=1, revision=0, payload=payload)
                session.add(state)
            if current != payload:
                state.revision += 1
                state.payload = current
            task.conversation_turn_sequence += 1
            task.revision += 1
            task.last_activity_at = datetime.now(UTC)
            response = {"reply": outcome.answer.reply, "module": module.name, "revision": state.revision,
                        "state": current, "final_answer_valid": True, "errors": outcome.errors,
                        "dialogue_outcome": getattr(adapter, "outcome", None),
                        "model": outcome.model, "model_calls": budget.model_calls,
                        "tool_calls": budget.tool_calls, "total_tokens": budget.total_tokens,
                        "workflow_run_id": str(run_id), "replayed": False}
            session.add(CapabilityTurn(task_id=task_id, module=module.name,
                client_message_id=request.client_message_id, request_hash=digest,
                sequence=task.conversation_turn_sequence, user_message=request.message,
                assistant_reply=outcome.answer.reply, response=response))
            workflows.append_event(run, "agent.committed", {"module": module.name, "revision": state.revision})
            workflows.transition(run, WorkflowPhase.RESPONDING, reason="validated_domain_answer")
            workflows.complete_run(run, response_payload=response, resulting_preference_revision=state.revision)
            return response
    except Exception:
        with session_factory.begin() as session:
            workflows = _workflows(session, module)
            run = workflows.owned_run(user_id=user_id, run_id=run_id, lock=True)
            if run.lease_owner == lease_owner:
                workflows.fail_run(run, code="CAPABILITY.EXECUTION_FAILED", retryable=True)
        raise
