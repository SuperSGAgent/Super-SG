from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.workflows import WorkflowConflictError, WorkflowNotFoundError
from api.persistence.models import RentalWorkflowRun, RentalWorkflowToolRun
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_acquisition,
    authorize_listing_search,
)
from api.services.workflows import RentalWorkflowService

router = APIRouter(prefix="/api/v1/rental-workflows", tags=["rental-workflows"])
admin_router = APIRouter(
    prefix="/api/v1/admin/rental-workflows", tags=["admin-rental-workflows"]
)


def workflow_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(workflow_session)]
User = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)]
Admin = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_acquisition)]


def _run_response(run: RentalWorkflowRun) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "task_id": str(run.task_id),
        "client_message_id": run.client_message_id,
        "status": run.status,
        "phase": run.phase,
        "expected_preference_revision": run.expected_preference_revision,
        "resulting_preference_revision": run.resulting_preference_revision,
        "max_tool_calls": run.max_tool_calls,
        "tool_calls_used": run.tool_calls_used,
        "time_budget_ms": run.time_budget_ms,
        "attempt_count": run.attempt_count,
        "release_id": str(run.release_id) if run.release_id else None,
        "last_error_code": run.last_error_code,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "completed_at": run.completed_at,
    }


def _event_response(event: Any) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "sequence": event.sequence,
        "event_type": event.event_type,
        "phase": event.phase,
        "payload": dict(event.payload or {}),
        "created_at": event.created_at,
    }


@router.get("/{run_id}")
def get_run(run_id: UUID, principal: User, session: Db) -> dict[str, Any]:
    try:
        run = RentalWorkflowService(session).owned_run(
            user_id=principal.subject, run_id=run_id
        )
        session.rollback()
        return _run_response(run)
    except WorkflowNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc


@router.get("/{run_id}/events")
def list_events(
    run_id: UUID,
    principal: User,
    session: Db,
    after: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    try:
        events = RentalWorkflowService(session).events_after(
            user_id=principal.subject, run_id=run_id, after=after
        )
        session.rollback()
        return {"items": [_event_response(event) for event in events]}
    except WorkflowNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc


@router.get("/{run_id}/events/stream")
def stream_events(
    run_id: UUID,
    principal: User,
    session: Db,
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    cursor = after
    if last_event_id:
        try:
            cursor = max(cursor, int(last_event_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "WORKFLOW.INVALID_EVENT_CURSOR"}
            ) from exc
    try:
        RentalWorkflowService(session).owned_run(
            user_id=principal.subject, run_id=run_id
        )
        session.rollback()
    except WorkflowNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc

    def generate() -> Iterator[str]:
        nonlocal cursor
        idle_polls = 0
        while True:
            with SessionFactory() as stream_session:
                service = RentalWorkflowService(stream_session)
                try:
                    events = service.events_after(
                        user_id=principal.subject,
                        run_id=run_id,
                        after=cursor,
                    )
                    run = service.owned_run(
                        user_id=principal.subject, run_id=run_id
                    )
                except WorkflowNotFoundError:
                    return
                terminal = run.status in {"completed", "failed", "cancelled"}
            if events:
                idle_polls = 0
                for event in events:
                    cursor = event.sequence
                    payload = json.dumps(
                        _event_response(event), default=str, separators=(",", ":")
                    )
                    yield f"id: {event.sequence}\nevent: {event.event_type}\ndata: {payload}\n\n"
            elif terminal:
                return
            else:
                idle_polls += 1
                if idle_polls % 30 == 0:
                    yield ": keep-alive\n\n"
                time.sleep(0.5)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@admin_router.get("/tool-runs")
def list_tool_runs(
    _principal: Admin,
    session: Db,
    tool_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    statement = select(RentalWorkflowToolRun).order_by(
        RentalWorkflowToolRun.created_at.desc()
    )
    if tool_status:
        statement = statement.where(RentalWorkflowToolRun.status == tool_status)
    items = session.scalars(statement.limit(limit)).all()
    session.rollback()
    return {
        "items": [
            {
                "id": str(item.id),
                "run_id": str(item.run_id),
                "task_id": str(item.task_id),
                "tool_name": item.tool_name,
                "tool_version": item.tool_version,
                "status": item.status,
                "phase": item.phase,
                "attempt_count": item.attempt_count,
                "max_attempts": item.max_attempts,
                "expected_preference_revision": item.expected_preference_revision,
                "result_preference_revision": item.result_preference_revision,
                "error_code": item.error_code,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in items
        ]
    }


@admin_router.post("/tool-runs/{tool_run_id}/cancel")
def cancel_tool_run(
    tool_run_id: UUID,
    principal: Admin,
    session: Db,
) -> dict[str, Any]:
    try:
        tool_run = RentalWorkflowService(session).cancel_tool(
            tool_run_id, actor=principal.subject
        )
        session.commit()
        return {"id": str(tool_run.id), "status": tool_run.status}
    except WorkflowNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except WorkflowConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc
