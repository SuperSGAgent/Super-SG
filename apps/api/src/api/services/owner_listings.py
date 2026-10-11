"""Owner publication uses the shared normalizer within one caller-owned transaction."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy.orm import Session

from api.domain.normalization import (
    FieldStatus,
    NormalizeListingRequest,
    OverallOutcome,
    normalize_fields,
)
from api.domain.owner_listing import (
    FINGERPRINT_VERSION,
    FinalizeRequest,
    OwnerDraft,
    OwnerFieldIssue,
    OwnerIntakeError,
    OwnerListingDraft,
    OwnerPublishResult,
    content_digest,
)
from api.persistence.models import ListingSource, OwnerListingSubmission
from api.persistence.owner_listings import OwnerListingRepository
from api.services.normalization import (
    USER_PROVIDED_SOURCE_TYPES,
    normalize_single_listing,
)

FIELD_LABELS = {
    "address": "地址",
    "monthly_rent_sgd": "正数 SGD 月租",
    "rental_mode": "整租或合租模式",
}


def assess_owner_draft(
    value: dict | None,
) -> tuple[OwnerDraft | None, tuple[OwnerFieldIssue, ...]]:
    """Model readiness never authorizes persistence; validate its actual proposal."""
    try:
        draft = OwnerDraft.model_validate(value or {})
    except ValidationError as exc:
        return None, _validation_issues(exc)
    try:
        complete = OwnerListingDraft.model_validate(draft.model_dump())
    except ValidationError as exc:
        return draft, _validation_issues(exc)
    return complete, ()


def _validation_issues(error: ValidationError) -> tuple[OwnerFieldIssue, ...]:
    return tuple(
        OwnerFieldIssue(
            field=str(item["loc"][0]) if item["loc"] else "listing",
            code="OWNER_INTAKE.INVALID_FIELD",
            message=f"请补充或更正{FIELD_LABELS.get(str(item['loc'][0]), str(item['loc'][0]))}。"
            if item["loc"]
            else "请更正房源信息。",
        )
        for item in error.errors(include_input=False, include_context=False)
    )


def publish_owner_listing(
    session: Session, *, owner: str, request: FinalizeRequest, source_id: str
) -> OwnerPublishResult:
    repository = OwnerListingRepository(session)
    request_hash = content_digest({"version": FINGERPRINT_VERSION, "request": request})
    repository.lock("owner-operation", owner, str(request.upload_session_id))
    receipt = repository.receipt(owner, request.upload_session_id)
    if receipt is not None:
        if receipt.request_hash != request_hash:
            raise OwnerIntakeError("OWNER_INTAKE.IDEMPOTENCY_CONFLICT", 409)
        return OwnerPublishResult.model_validate(receipt.response_payload).model_copy(
            update={"replayed": True}
        )

    try:
        configured_source_id = UUID(source_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise OwnerIntakeError("INTAKE.SOURCE_NOT_CONFIGURED", 503) from exc
    source = session.get(ListingSource, configured_source_id)
    if source is None or source.source_type not in USER_PROVIDED_SOURCE_TYPES:
        raise OwnerIntakeError("INTAKE.SOURCE_NOT_CONFIGURED", 503)

    draft = request.listing
    raw_fields = draft.raw_fields()
    normalized = normalize_fields(raw_fields, approved_source_contract=False)
    issues = tuple(
        OwnerFieldIssue(
            field=name,
            code=field.issue_code or "OWNER_INTAKE.INVALID_FIELD",
            message="请更正此字段。",
        )
        for name, field in normalized.fields.items()
        if field.status in {FieldStatus.INVALID, FieldStatus.AMBIGUOUS}
    )
    if issues:
        raise OwnerIntakeError("OWNER_INTAKE.INVALID_FIELDS", 422, issues)

    assets = repository.media(owner, request.upload_session_id, request.media_ids)
    if len(assets) != len(request.media_ids) or any(
        asset.listing_id is not None for asset in assets
    ):
        raise OwnerIntakeError("OWNER_INTAKE.MEDIA_INVALID", 422)
    if not any(asset.media_type == "image" for asset in assets):
        raise OwnerIntakeError("MEDIA.IMAGE_REQUIRED", 422)
    fingerprint = content_digest(
        {
            "version": FINGERPRINT_VERSION,
            "fields": {name: field.value for name, field in normalized.fields.items()},
            "rental_mode": draft.rental_mode,
            "lease_term": draft.lease_term,
            "media_hashes": sorted({asset.sha256 for asset in assets}),
        }
    )
    repository.lock("owner-content", owner, str(source.id), fingerprint)
    duplicate = repository.duplicate(owner, source.id, fingerprint)
    submission_id = uuid4()
    if duplicate:
        listing = repository.listing(duplicate.listing_id)
        if listing is None:
            raise OwnerIntakeError("OWNER_INTAKE.RESULT_UNAVAILABLE", 409)
        observation_id = duplicate.observation_id
        outcome = "duplicate"
        media_count = repository.media_count(listing.id)
    else:
        now = datetime.now(UTC)
        result = normalize_single_listing(
            session,
            NormalizeListingRequest(
                source_id=source.id,
                source_provenance="user_provided",
                external_listing_id=f"owner-{submission_id}",
                observed_at=now,
                fields=raw_fields,
            ),
            evidence={"status": "active", "lease_term": draft.lease_term},
        )
        if (
            result.outcome != OverallOutcome.RECORDED
            or result.identity.listing_id is None
            or result.observation_id is None
        ):
            raise OwnerIntakeError("OWNER_INTAKE.NORMALIZATION_REJECTED", 422)
        listing = repository.listing(result.identity.listing_id)
        if listing is None:
            raise OwnerIntakeError("OWNER_INTAKE.RESULT_UNAVAILABLE", 409)
        listing.listing_type = "room" if draft.rental_mode == "shared" else "whole_unit"
        listing.listed_at = now
        listing.publication_status = "published"
        listing.published_by = owner
        listing.published_at = now
        repository.attach(listing.id, assets, request.media_ids)
        observation_id = result.observation_id
        outcome = "created"
        media_count = len(assets)

    response = OwnerPublishResult(
        listing_id=listing.id,
        submission_id=submission_id,
        media_count=media_count,
        status=listing.status,
        publication_status=listing.publication_status,
        outcome=outcome,
    )
    repository.record(
        OwnerListingSubmission(
            id=submission_id,
            owner_user_id=owner,
            upload_session_id=request.upload_session_id,
            source_id=source.id,
            request_hash=request_hash,
            fingerprint_version=FINGERPRINT_VERSION,
            content_fingerprint=fingerprint,
            outcome=outcome,
            listing_id=listing.id,
            observation_id=observation_id,
            response_payload=response.model_dump(mode="json"),
        )
    )
    return response
