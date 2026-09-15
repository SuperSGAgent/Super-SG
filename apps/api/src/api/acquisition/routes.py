from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.acquisition.adapters import network_adapter_for
from api.acquisition.domain import AcquisitionError
from api.acquisition.feed_import import Authorized99coImportService
from api.acquisition.repository import AcquisitionRepository, ReviewConflictError
from api.acquisition.schemas import (
    ApproveCommand,
    Authorized99coImport,
    BulkApproveCommand,
    BulkPublishCommand,
    BulkRejectCommand,
    CoreListingDelete,
    CoreListingUpdate,
    JobControl,
    JobCreate,
    RejectCommand,
    SourceCreate,
    SourceScheduleUpdate,
)
from api.acquisition.service import PromotionService
from api.acquisition.storage import SupabaseObjectStorage
from api.config import settings
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    _permissions,
    authorize_admin_audit,
    authorize_admin_data,
    authorize_listing_acquisition,
    authorize_listing_review,
    verify_access_token,
)

router = APIRouter(prefix="/api/v1/acquisition", tags=["admin-acquisition"])


def _repository():
    with SessionFactory.begin() as session:
        yield AcquisitionRepository(session)


Repo = Annotated[AcquisitionRepository, Depends(_repository)]
Acquirer = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_acquisition)]
Reviewer = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_review)]
DataAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_data)]
AuditAdmin = Annotated[AuthenticatedPrincipal, Depends(authorize_admin_audit)]


def authorize_acquisition_read(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    allowed = {
        settings.LISTING_ACQUIRE_PERMISSION.strip(),
        settings.LISTING_REVIEW_PERMISSION.strip(),
    }
    if not (_permissions(principal.claims) & (allowed - {""})):
        raise HTTPException(
            status_code=403, detail={"code": "AUTH.ACQUISITION_READ_FORBIDDEN"}
        )
    return principal


Reader = Annotated[AuthenticatedPrincipal, Depends(authorize_acquisition_read)]


@router.get("/sources")
def list_sources(_principal: Acquirer, repository: Repo) -> list[dict[str, Any]]:
    return repository.list_sources()


@router.get("/listing-sources")
def list_listing_sources(_principal: Reader, repository: Repo) -> list[dict[str, Any]]:
    return repository.list_listing_sources()


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def create_source(
    command: SourceCreate, _principal: Acquirer, repository: Repo
) -> dict[str, Any]:
    return repository.create_source(**command.model_dump())


@router.put("/sources/{source_id}/schedule")
def update_source_schedule(
    source_id: UUID,
    command: SourceScheduleUpdate,
    _principal: Acquirer,
    repository: Repo,
) -> dict[str, Any]:
    adapter_key = repository.source_adapter_key(str(source_id))
    if adapter_key == "99co_authorized":
        raise HTTPException(
            status_code=409,
            detail={"code": "ACQUISITION.IMPORT_ONLY_SOURCE"},
        )
    if adapter_key == "hozuko":
        raise HTTPException(
            status_code=409,
            detail={"code": "ACQUISITION.MANUAL_ONLY_SOURCE"},
        )
    if adapter_key in {
        "rentinsingapore",
        "hozuko",
    } and settings.APP_ENV.strip().lower() not in {
        "local",
        "development",
        "test",
    }:
        raise HTTPException(
            status_code=403,
            detail={"code": "ACQUISITION.LOCAL_SOURCE_DISABLED"},
        )
    result = repository.update_source_schedule(str(source_id), **command.model_dump())
    if result is None:
        raise HTTPException(
            status_code=404, detail={"code": "ACQUISITION.SOURCE_NOT_FOUND"}
        )
    return result


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
def create_job(
    command: JobCreate, principal: Acquirer, repository: Repo
) -> dict[str, Any]:
    if command.snapshot.adapter_key in {"rentinsingapore", "hozuko"}:
        if settings.APP_ENV.strip().lower() not in {"local", "development", "test"}:
            raise HTTPException(
                status_code=403,
                detail={"code": "ACQUISITION.LOCAL_SOURCE_DISABLED"},
            )
        if command.parameters.request_interval_ms < 2_000:
            raise HTTPException(
                status_code=422,
                detail={"code": "ACQUISITION.RATE_LIMIT_TOO_LOW"},
            )
    if command.snapshot.adapter_key == "hozuko" and (
        command.parameters.mode != "incremental"
        or command.parameters.item_limit is None
        or command.parameters.item_limit > 20
        or command.parameters.page_limit != 1
        or command.parameters.strict_publication_window
    ):
        raise HTTPException(
            status_code=422,
            detail={"code": "ACQUISITION.SITEMAP_SOURCE_MUST_BE_BOUNDED"},
        )
    try:
        network_adapter_for(command.snapshot).validate_snapshot(command.snapshot)
    except AcquisitionError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code},
        ) from exc
    try:
        return repository.create_job(
            source_id=command.source_id,
            requested_by=principal.subject,
            snapshot=command.snapshot,
            parameters=command.parameters,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "ACQUISITION.SOURCE_NOT_FOUND"}
        ) from exc


@router.post("/imports/99co-authorized", status_code=status.HTTP_201_CREATED)
def import_99co_authorized(
    command: Authorized99coImport,
    principal: Acquirer,
    repository: Repo,
) -> dict[str, Any]:
    if settings.APP_ENV.strip().lower() not in {"local", "development", "test"}:
        raise HTTPException(
            status_code=403,
            detail={"code": "ACQUISITION.LOCAL_IMPORT_DISABLED"},
        )
    try:
        return Authorized99coImportService(
            repository,
            SupabaseObjectStorage(
                settings.ACQUISITION_STORAGE_URL,
                settings.ACQUISITION_STORAGE_SERVICE_KEY,
            ),
            bucket=settings.ACQUISITION_STAGING_BUCKET,
        ).import_file(
            command.content.encode("utf-8"),
            filename=command.filename,
            requested_by=principal.subject,
            authorization_reference=command.authorization_reference,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "ACQUISITION.AUTHORIZED_IMPORT_INVALID",
                "message": str(exc),
            },
        ) from exc


@router.get("/jobs/{job_id}")
def get_job(job_id: str, _principal: Acquirer, repository: Repo) -> dict[str, Any]:
    job = repository.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=404, detail={"code": "ACQUISITION.JOB_NOT_FOUND"}
        )
    return job


@router.get("/jobs")
def list_jobs(
    _principal: Acquirer,
    repository: Repo,
    limit: int = Query(50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return repository.list_jobs(limit=limit)


@router.post("/jobs/{job_id}/control")
def control_job(
    job_id: str, command: JobControl, _principal: Acquirer, repository: Repo
) -> dict[str, str]:
    if not repository.control_job(job_id, command.action):
        raise HTTPException(
            status_code=409, detail={"code": "ACQUISITION.INVALID_JOB_TRANSITION"}
        )
    return {"status": "accepted"}


@router.get("/items")
def list_items(
    _principal: Reader,
    repository: Repo,
    review_status: str | None = None,
    job_id: UUID | None = None,
    include_duplicates: bool = False,
    include_availability_warnings: bool = False,
    limit: int = Query(500, ge=1, le=1000),
) -> list[dict[str, Any]]:
    items = repository.list_items(
        status=review_status,
        job_id=str(job_id) if job_id is not None else None,
        include_duplicates=include_duplicates,
        include_availability_warnings=include_availability_warnings,
        limit=limit,
    )
    storage = SupabaseObjectStorage(
        settings.ACQUISITION_STORAGE_URL,
        settings.ACQUISITION_STORAGE_SERVICE_KEY,
    )
    for item in items:
        for media in item.get("media", []):
            try:
                media["preview_url"] = storage.create_signed_url(
                    bucket=media["bucket"], path=media["object_path"]
                )
            except (KeyError, ValueError, RuntimeError):
                # A missing preview must not hide the review evidence or actions.
                media["preview_url"] = None
    return items


@router.post("/items/{item_id}/reject")
def reject_item(
    item_id: str, command: RejectCommand, principal: Reviewer, repository: Repo
) -> dict[str, str]:
    if not repository.reject_item(
        item_id, command.revision_id, principal.subject, command.reason
    ):
        raise HTTPException(
            status_code=409, detail={"code": "ACQUISITION.REVIEW_CONFLICT"}
        )
    return {"status": "rejected"}


@router.post("/items/{item_id}/approve")
def approve_item(
    item_id: str, command: ApproveCommand, principal: Reviewer, repository: Repo
) -> dict[str, object]:
    try:
        with repository.session.begin_nested():
            return PromotionService(
                repository,
                SupabaseObjectStorage(
                    settings.ACQUISITION_STORAGE_URL,
                    settings.ACQUISITION_STORAGE_SERVICE_KEY,
                ),
                media_bucket=settings.LISTING_MEDIA_BUCKET,
            ).approve(item_id, principal.subject, command.revision_id)
    except ReviewConflictError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "ACQUISITION.REVIEW_CONFLICT"}
        ) from exc
    # The item command is the transaction boundary: unexpected import failures
    # become auditable per-item outcomes instead of aborting sibling reviews.
    except Exception as exc:  # noqa: BLE001
        repository.record_import_failure(item_id, principal.subject, str(exc))
        return {"item_id": item_id, "status": "import_failed", "error": str(exc)}


@router.post("/items/bulk-approve")
def bulk_approve(
    command: BulkApproveCommand, principal: Reviewer, repository: Repo
) -> list[dict[str, object]]:
    results = []
    for item_id in command.item_ids:
        try:
            with repository.session.begin_nested():
                result = PromotionService(
                    repository,
                    SupabaseObjectStorage(
                        settings.ACQUISITION_STORAGE_URL,
                        settings.ACQUISITION_STORAGE_SERVICE_KEY,
                    ),
                    media_bucket=settings.LISTING_MEDIA_BUCKET,
                ).approve(item_id, principal.subject)
            results.append(result)
        except ReviewConflictError:
            results.append({"item_id": item_id, "status": "conflict"})
        # Bulk review deliberately isolates every item-level import failure.
        except Exception as exc:  # noqa: BLE001
            repository.record_import_failure(item_id, principal.subject, str(exc))
            results.append(
                {"item_id": item_id, "status": "import_failed", "error": str(exc)}
            )
    return results


@router.post("/items/bulk-reject")
def bulk_reject(
    command: BulkRejectCommand, principal: Reviewer, repository: Repo
) -> list[dict[str, str]]:
    try:
        pairs = command.pairs()
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "ACQUISITION.BULK_BOUNDS"}
        ) from exc
    # Each decision uses a savepoint, so one conflict cannot reverse siblings.
    results = []
    for item_id, item in pairs:
        try:
            with repository.session.begin_nested():
                accepted = repository.reject_item(
                    item_id, item.revision_id, principal.subject, item.reason
                )
            results.append(
                {"item_id": item_id, "status": "rejected" if accepted else "conflict"}
            )
        # Bulk rejection reports one failed item without reversing siblings.
        except Exception:  # noqa: BLE001
            results.append({"item_id": item_id, "status": "failed"})
    return results


@router.get("/drafts")
def list_drafts(
    _principal: Reviewer, repository: Repo, limit: int = Query(100, ge=1, le=200)
) -> list[dict[str, Any]]:
    return repository.list_listing_drafts(limit)


@router.get("/listings")
def list_core_listings(
    _principal: Reviewer,
    repository: Repo,
    publication_status: Literal["draft", "published", "archived"] | None = None,
    listing_status: Literal["active", "unavailable"] | None = None,
    source_id: UUID | None = None,
    limit: int = Query(200, ge=1, le=500),
) -> list[dict[str, Any]]:
    listings = repository.list_core_listings(
        publication_status=publication_status,
        listing_status=listing_status,
        source_id=str(source_id) if source_id is not None else None,
        limit=limit,
    )
    storage = SupabaseObjectStorage(
        settings.ACQUISITION_STORAGE_URL,
        settings.ACQUISITION_STORAGE_SERVICE_KEY,
    )
    for listing in listings:
        for media in listing.get("media", []):
            try:
                media["preview_url"] = storage.create_signed_url(
                    bucket=media["bucket"], path=media["object_path"]
                )
            except (KeyError, ValueError, RuntimeError):
                media["preview_url"] = None
    return listings


@router.patch("/listings/{listing_id}")
def update_core_listing(
    listing_id: UUID,
    command: CoreListingUpdate,
    principal: DataAdmin,
    repository: Repo,
) -> dict[str, Any]:
    values = command.model_dump(exclude_unset=True, exclude={"reason"})
    if not values:
        raise HTTPException(
            status_code=422, detail={"code": "ACQUISITION.LISTING_UPDATE_EMPTY"}
        )
    result = repository.update_core_listing(
        str(listing_id),
        actor=principal.subject,
        reason=command.reason,
        changes=values,
    )
    if result is None:
        raise HTTPException(
            status_code=404, detail={"code": "ACQUISITION.LISTING_NOT_FOUND"}
        )
    return result


@router.delete("/listings/{listing_id}")
def delete_core_listing(
    listing_id: UUID,
    command: CoreListingDelete,
    principal: DataAdmin,
    repository: Repo,
) -> dict[str, Any]:
    if command.confirmation != str(listing_id):
        raise HTTPException(
            status_code=422,
            detail={"code": "ACQUISITION.LISTING_DELETE_CONFIRMATION_MISMATCH"},
        )
    deleted = repository.delete_core_listing(
        str(listing_id), actor=principal.subject, reason=command.reason
    )
    if deleted is None:
        raise HTTPException(
            status_code=404, detail={"code": "ACQUISITION.LISTING_NOT_FOUND"}
        )
    return {"id": str(listing_id), "status": "deleted"}


@router.get("/listing-audit")
def list_listing_admin_audit(
    _principal: AuditAdmin,
    repository: Repo,
    limit: int = Query(100, ge=1, le=500),
) -> list[dict[str, Any]]:
    return repository.list_listing_admin_audit(limit)


@router.post("/drafts/{listing_id}/publish")
def publish_draft(
    listing_id: str, principal: Reviewer, repository: Repo
) -> dict[str, Any]:
    published = repository.publish_listing(listing_id, principal.subject)
    if published is None:
        raise HTTPException(
            status_code=409, detail={"code": "ACQUISITION.DRAFT_PUBLISH_CONFLICT"}
        )
    return published


@router.post("/drafts/bulk-publish")
def bulk_publish_drafts(
    command: BulkPublishCommand, principal: Reviewer, repository: Repo
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for listing_id in command.listing_ids:
        try:
            with repository.session.begin_nested():
                published = repository.publish_listing(listing_id, principal.subject)
            results.append(
                published
                if published is not None
                else {"id": listing_id, "status": "conflict"}
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {"id": listing_id, "status": "failed", "error": str(exc)[:1000]}
            )
    return results
