from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.config import settings
from api.enrichment.domain import (
    ALL_PLACE_CATEGORIES,
    AmenityRecomputeInput,
    ManualGeoCorrection,
    PlaceSnapshotInput,
)
from api.enrichment.official_places import OfficialPlaceError, OfficialPlaceProvider
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_acquisition
from api.services.enrichment import (
    EnrichmentConflictError,
    EnrichmentNotFoundError,
    EnrichmentService,
)

router = APIRouter(prefix="/api/v1/admin/enrichment", tags=["admin-enrichment"])


def enrichment_session():
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(enrichment_session)]
Admin = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_acquisition)]


def _handle(error: Exception) -> HTTPException:
    if isinstance(error, EnrichmentNotFoundError):
        return HTTPException(status_code=404, detail={"code": error.code})
    if isinstance(error, EnrichmentConflictError):
        return HTTPException(
            status_code=409, detail={"code": error.code, "message": str(error)}
        )
    if isinstance(error, AddressProviderError):
        return HTTPException(status_code=503, detail={"code": error.code})
    return HTTPException(status_code=500, detail={"code": "ENRICHMENT.FAILED"})


@router.post("/properties/{property_id}/resolve")
def resolve_property(
    property_id: UUID, _principal: Admin, session: Db
) -> dict[str, Any]:
    try:
        fact = EnrichmentService(session).resolve_property(
            property_id,
            OneMapAddressProvider(
                token=settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN
            ),
        )
        session.commit()
        return EnrichmentService._fact_payload(fact)
    except (
        EnrichmentNotFoundError,
        EnrichmentConflictError,
        AddressProviderError,
    ) as exc:
        session.rollback()
        raise _handle(exc) from exc


@router.post("/properties/{property_id}/correct")
def correct_property(
    property_id: UUID,
    payload: ManualGeoCorrection,
    principal: Admin,
    session: Db,
) -> dict[str, Any]:
    try:
        fact = EnrichmentService(session).correct_property(
            property_id, payload, actor=principal.subject
        )
        session.commit()
        return EnrichmentService._fact_payload(fact)
    except (EnrichmentNotFoundError, EnrichmentConflictError) as exc:
        session.rollback()
        raise _handle(exc) from exc


@router.post("/place-snapshots")
def sync_place_snapshot(
    payload: PlaceSnapshotInput, _principal: Admin, session: Db
) -> dict[str, Any]:
    try:
        snapshot = EnrichmentService(session).sync_snapshot(payload)
        session.commit()
        return {
            "id": str(snapshot.id),
            "provider": snapshot.provider,
            "dataset_key": snapshot.dataset_key,
            "snapshot_version": snapshot.snapshot_version,
            "status": snapshot.status,
            "checksum": snapshot.checksum,
        }
    except EnrichmentConflictError as exc:
        session.rollback()
        raise _handle(exc) from exc


@router.post("/listings/{listing_id}/recompute")
def recompute_listing(
    listing_id: UUID,
    payload: AmenityRecomputeInput,
    _principal: Admin,
    session: Db,
) -> dict[str, Any]:
    try:
        EnrichmentService(session).recompute_listing(
            listing_id, radius_m=payload.radius_m
        )
        result = EnrichmentService(session).listing_payload(listing_id)
        session.commit()
        return result
    except (EnrichmentNotFoundError, EnrichmentConflictError) as exc:
        session.rollback()
        raise _handle(exc) from exc


@router.get("/listings/{listing_id}")
def get_listing_enrichment(
    listing_id: UUID, _principal: Admin, session: Db
) -> dict[str, Any]:
    try:
        result = EnrichmentService(session).listing_payload(listing_id)
        session.rollback()
        return result
    except EnrichmentNotFoundError as exc:
        session.rollback()
        raise _handle(exc) from exc


@router.get("/data-health")
def get_data_health(_principal: Admin, session: Db) -> dict[str, Any]:
    datasets = EnrichmentService(session).dataset_health()
    return {
        "datasets": datasets,
        "unconfigured_categories": [
            category
            for category in ALL_PLACE_CATEGORIES
            if category not in {row["category"] for row in datasets}
        ],
    }


@router.post("/official-datasets/{dataset_key}/sync")
def sync_official_dataset(
    dataset_key: str, _principal: Admin, session: Db
) -> dict[str, Any]:
    try:
        snapshot = EnrichmentService(session).sync_official(
            dataset_key, OfficialPlaceProvider()
        )
        session.commit()
        if snapshot.status == "failed":
            raise HTTPException(
                status_code=503,
                detail={
                    "code": OfficialPlaceError.code,
                    "attempt_id": str(snapshot.id),
                },
            )
        return {
            "id": str(snapshot.id),
            "status": snapshot.status,
            "checksum": snapshot.checksum,
            "coverage": snapshot.coverage,
        }
    except EnrichmentConflictError as exc:
        session.rollback()
        raise _handle(exc) from exc
