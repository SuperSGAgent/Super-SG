from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from api.commute.domain import CommuteBatchRequest
from api.commute.providers import OneMapRouteProvider
from api.config import settings
from api.domain.workflows import ToolRunStatus, WorkflowPhase
from api.persistence.models import UserTask
from api.persistence.session import SessionFactory
from api.services.commutes import CommuteService
from api.services.enrichment import EnrichmentService
from api.services.workflows import RentalWorkflowService


def run_once(
    *,
    tool_names: set[str] | None = None,
    worker_id: str | None = None,
) -> bool:
    active_worker_id = worker_id or settings.WORKFLOW_WORKER_ID
    with SessionFactory.begin() as session:
        tool_run = RentalWorkflowService(session).claim_async_tool(
            worker_id=active_worker_id,
            lease_seconds=settings.WORKFLOW_LEASE_SECONDS,
            tool_names=tool_names,
        )
    if tool_run is None:
        return False

    try:
        if tool_run.tool_name not in {
            "preferences.snapshot",
            "listings.enrich_amenities",
            "routes.calculate_commutes",
        }:
            raise ValueError("WORKFLOW.UNKNOWN_EXECUTOR")
        with SessionFactory() as session:
            if tool_run.tool_name == "preferences.snapshot":
                task = session.scalar(
                    select(UserTask).where(UserTask.id == tool_run.task_id)
                )
                if task is None:
                    raise ValueError("WORKFLOW.TASK_NOT_FOUND")
                result = {
                    "preference_revision": task.preference_revision,
                    "preference_state": dict(task.preference_state or {}),
                }
            elif tool_run.tool_name == "listings.enrich_amenities":
                listing_id = tool_run.parameters["listing_id"]
                summary = EnrichmentService(session).recompute_listing(
                    UUID(str(listing_id)),
                    radius_m=int(tool_run.parameters.get("radius_m", 1000)),
                )
                session.commit()
                result = EnrichmentService._summary_payload(summary)
            else:
                task = session.scalar(
                    select(UserTask).where(UserTask.id == tool_run.task_id)
                )
                if task is None:
                    raise ValueError("WORKFLOW.TASK_NOT_FOUND")
                request = CommuteBatchRequest.model_validate(
                    tool_run.parameters["request"]
                )
                try:
                    result = CommuteService(session).calculate_batch(
                        user_id=task.user_id,
                        request=request,
                        provider=OneMapRouteProvider(
                            settings.ONEMAP_ROUTE_TOKEN,
                            timeout_seconds=settings.ONEMAP_ROUTE_TIMEOUT_SECONDS,
                        ),
                    )
                    session.commit()
                except Exception:
                    # Provider health/circuit state is operational evidence and
                    # must survive the failed attempt. No route row is flushed
                    # before a successful provider response.
                    session.commit()
                    raise
        with SessionFactory.begin() as session:
            service = RentalWorkflowService(session)
            final_status = service.complete_async_tool(
                tool_run_id=tool_run.id,
                worker_id=active_worker_id,
                result=result,
            )
            if (
                tool_run.tool_name == "routes.calculate_commutes"
                and final_status == ToolRunStatus.SUCCEEDED
            ):
                run = service.run_by_id(tool_run.run_id, lock=True)
                service.transition(
                    run, WorkflowPhase.COMPARING, reason="commute_batch_completed"
                )
                service.transition(
                    run, WorkflowPhase.RESPONDING, reason="route_evidence_available"
                )
                service.complete_run(
                    run,
                    response_payload={"commute_result": result},
                    resulting_preference_revision=tool_run.expected_preference_revision,
                )
            elif (
                tool_run.tool_name == "routes.calculate_commutes"
                and final_status == ToolRunStatus.STALE
            ):
                CommuteService(session).mark_revision_stale(
                    task_id=tool_run.task_id,
                    preference_revision=tool_run.expected_preference_revision,
                )
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", None) or str(exc)
        retryable = getattr(exc, "retryable", None)
        if retryable is None:
            retryable = code not in {
                "WORKFLOW.UNKNOWN_EXECUTOR",
                "WORKFLOW.TASK_NOT_FOUND",
            }
        with SessionFactory.begin() as session:
            service = RentalWorkflowService(session)
            final_status = service.fail_async_tool(
                tool_run_id=tool_run.id,
                worker_id=active_worker_id,
                code=code,
                detail=type(exc).__name__,
                retryable=retryable,
            )
            if (
                tool_run.tool_name == "routes.calculate_commutes"
                and final_status == ToolRunStatus.FAILED
            ):
                run = service.run_by_id(tool_run.run_id, lock=True)
                service.fail_run(run, code=code, retryable=False)
    return True
