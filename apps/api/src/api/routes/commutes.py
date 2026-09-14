from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from api.commute.domain import (
    CommuteBatchRequest,
    DestinationConfirmRequest,
    DestinationResolveRequest,
    TimeSemantics,
)
from api.domain.workflows import WorkflowPhase
from api.enrichment.providers import OneMapAddressProvider
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_search,
    permissions_for,
)
from api.services.commutes import (
    CommuteConflictError,
    CommuteNotFoundError,
    CommuteService,
)
from api.services.workflows import RentalWorkflowService

router = APIRouter(prefix="/api/v1/commutes", tags=["commutes"])


def commute_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(commute_session)]
User = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)]


def _destination(item: object) -> dict[str, object]:
    return {
        "id": str(item.id),
        "task_id": str(item.task_id),
        "kind": item.kind,
        "revision": item.revision,
        "raw_text": item.raw_text,
        "standardized_address": item.standardized_address,
        "postal_code": item.postal_code,
        "latitude": float(item.latitude) if item.latitude is not None else None,
        "longitude": float(item.longitude) if item.longitude is not None else None,
        "precision": item.precision,
        "ambiguous": item.ambiguous,
        "candidates": list(item.candidates or []),
        "confirmed_by_user": item.confirmed_by_user,
        "provider": item.provider,
        "provider_version": item.provider_version,
        "expires_at": item.expires_at,
    }


@router.post("/destinations", status_code=status.HTTP_201_CREATED)
def resolve_destination(
    request: DestinationResolveRequest, principal: User, session: Db
) -> dict[str, object]:
    try:
        item = CommuteService(session).resolve_destination(
            user_id=principal.subject,
            task_id=UUID(request.task_id),
            kind=request.kind,
            raw_text=request.raw_text,
            preference_revision=request.preference_revision,
            provider=OneMapAddressProvider(),
        )
        session.commit()
        return _destination(item)
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc


@router.post("/destinations/{destination_id}/confirm")
def confirm_destination(
    destination_id: UUID,
    request: DestinationConfirmRequest,
    principal: User,
    session: Db,
) -> dict[str, object]:
    try:
        item = CommuteService(session).confirm_destination(
            user_id=principal.subject,
            destination_id=destination_id,
            candidate_index=request.candidate_index,
            preference_revision=request.preference_revision,
        )
        session.commit()
        return _destination(item)
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc


@router.get("/destinations")
def list_destinations(
    task_id: Annotated[UUID, Query()], principal: User, session: Db
) -> dict[str, object]:
    try:
        items = CommuteService(session).current_destinations(
            user_id=principal.subject, task_id=task_id
        )
        session.rollback()
        return {"items": [_destination(item) for item in items]}
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
def create_commute_job(
    request: CommuteBatchRequest, principal: User, session: Db
) -> dict[str, object]:
    task_id = UUID(request.task_id)
    try:
        if request.time_semantics is TimeSemantics.ARRIVE_BY:
            raise HTTPException(
                status_code=422,
                detail={"code": "ROUTE.TIME_SEMANTICS_UNSUPPORTED"},
            )
        CommuteService(session).require_route_destination(
            user_id=principal.subject,
            task_id=task_id,
            destination_id=UUID(request.destination_id),
            preference_revision=request.preference_revision,
        )
        digest = hashlib.sha256(
            json.dumps(request.model_dump(mode="json"), sort_keys=True).encode()
        ).hexdigest()
        workflow = RentalWorkflowService(session)
        started = workflow.start(
            user_id=principal.subject,
            task_id=task_id,
            client_message_id=f"commute:{uuid.uuid4()}",
            request_hash=digest,
            expected_preference_revision=request.preference_revision,
            release_id=None,
            max_tool_calls=1,
            time_budget_ms=60_000,
            lease_owner=f"api:commute:{uuid.uuid4()}",
            lease_seconds=45,
        )
        run = started.run
        workflow.transition(
            run, WorkflowPhase.VALIDATING, reason="commute_request_validated"
        )
        workflow.transition(
            run, WorkflowPhase.QUERYING, reason="ranked_candidates_received"
        )
        workflow.transition(run, WorkflowPhase.ENRICHING, reason="route_batch_queued")
        tool = workflow.authorize_tool(
            run,
            tool_name="routes.calculate_commutes",
            proposal_id="ranked-top-k-route-batch",
            parameters={"request": request.model_dump(mode="json")},
            permissions=permissions_for(principal),
            expected_preference_revision=request.preference_revision,
        )
        session.commit()
        return {
            "run_id": str(run.id),
            "tool_run_id": str(tool.id),
            "status": tool.status,
        }
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from exc


@router.get("/routes")
def list_routes(
    task_id: Annotated[UUID, Query()], principal: User, session: Db
) -> dict[str, object]:
    try:
        items = CommuteService(session).list_routes(
            user_id=principal.subject, task_id=task_id
        )
        session.rollback()
        return {"items": items}
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from exc
