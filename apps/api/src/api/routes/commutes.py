from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.commute.advisor_domain import AdvisorRouteProgress, AdvisorRouteRequest
from api.commute.domain import (
    CommuteBatchRequest,
    DestinationConfirmRequest,
    DestinationResolveRequest,
    TimeSemantics,
)
from api.commute.estimates import CommuteEstimateRequest, CommuteEstimateResponse
from api.config import settings
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.persistence.models import AdvisorRouteBatch
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_listing_search,
)
from api.services.advisor_routes import AdvisorRouteService
from api.services.commute_estimates import CommuteEstimateService
from api.services.commutes import (
    CommuteConflictError,
    CommuteNotFoundError,
    CommuteService,
)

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
            provider=OneMapAddressProvider(
                token=settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN
            ),
        )
        session.commit()
        return _destination(item)
    except AddressProviderError as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail={"code": exc.code}) from None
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
    if request.time_semantics is TimeSemantics.ARRIVE_BY:
        raise HTTPException(
            status_code=422, detail={"code": "ROUTE.TIME_SEMANTICS_UNSUPPORTED"}
        )
    typed = AdvisorRouteRequest(
        client_request_id=uuid.uuid4(),
        task_id=UUID(request.task_id),
        destination_id=UUID(request.destination_id),
        preference_revision=request.preference_revision,
        mode=request.mode,
        time_semantics="depart_at",
        travel_at=request.travel_at,
        timezone=request.timezone,
        max_walk_distance_m=request.max_walk_distance_m,
        max_transfers=request.max_transfers,
    )
    try:
        batch = AdvisorRouteService(session).start(
            user_id=principal.subject,
            request=typed,
            top_n_limit=request.max_provider_calls,
        )
        session.commit()
        return {
            "run_id": str(batch.workflow_run_id),
            "tool_run_id": str(batch.id),
            "batch_id": str(batch.id),
            "status": batch.status,
        }
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from None
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from None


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


@router.get("/advisor-status")
def advisor_route_status(_principal: User) -> dict[str, object]:
    return {
        "available": settings.route_provider_ready,
        "reason_code": None
        if settings.route_provider_ready
        else "ROUTE.PROVIDER_NOT_CONFIGURED",
        "supported_modes": ["transit", "walk"],
        "supports_arrive_by": False,
    }


@router.post("/advisor-estimates", response_model=CommuteEstimateResponse)
def estimate_advisor_commute(request: CommuteEstimateRequest, principal: User, session: Db):
    try:
        result = CommuteEstimateService(session).start(user_id=principal.subject, request=request)
        session.commit()
        return result
    except AddressProviderError as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail={"code": exc.code}) from None
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from None
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from None


@router.post(
    "/advisor-batches",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AdvisorRouteProgress,
)
def create_advisor_route_batch(
    request: AdvisorRouteRequest, principal: User, session: Db
) -> dict[str, object]:
    try:
        service = AdvisorRouteService(session)
        batch = service.start(user_id=principal.subject, request=request)
        session.commit()
        return service.progress(batch)
    except CommuteNotFoundError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": exc.code}) from None
    except CommuteConflictError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code}) from None


@router.get("/advisor-batches/{batch_id}", response_model=AdvisorRouteProgress)
def get_advisor_route_batch(
    batch_id: UUID, principal: User, session: Db
) -> dict[str, object]:
    service = AdvisorRouteService(session)
    try:
        return service.progress(
            service.owned(user_id=principal.subject, batch_id=batch_id)
        )
    except CommuteNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from None


@router.get("/advisor-batches")
def latest_advisor_route_batch(
    task_id: Annotated[UUID, Query()], principal: User, session: Db
) -> dict[str, object]:
    try:
        CommuteService(session)._owned_task(principal.subject, task_id)
        batch = session.scalar(
            select(AdvisorRouteBatch)
            .where(
                AdvisorRouteBatch.user_id == principal.subject,
                AdvisorRouteBatch.task_id == task_id,
            )
            .order_by(AdvisorRouteBatch.created_at.desc())
            .limit(1)
        )
        return {
            "batch": AdvisorRouteService(session).progress(batch) if batch else None
        }
    except CommuteNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": exc.code}) from None
