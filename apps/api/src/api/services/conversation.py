import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.config import settings
from api.domain.conversation import (
    CONVERSATION_FIELDS,
    NORMALIZATION_FIELDS,
    ConversationTurnRequest,
    ConversationTurnResponse,
    DraftListing,
    ExtractionEnvelope,
    empty_draft,
)
from api.domain.normalization import (
    FieldStatus,
    NormalizeListingRequest,
    OverallOutcome,
    RawListingFields,
    normalize_fields,
)
from api.providers.extraction import ExtractionProvider, ProviderConfigurationError
from api.services.normalization import normalize_single_listing

REQUIRED_FIELDS = ("property_address", "monthly_rent_sgd")


def _status_map(values: dict[str, Any]) -> dict[str, FieldStatus]:
    raw = {field: values.get(field) for field in NORMALIZATION_FIELDS}
    normalized = normalize_fields(RawListingFields.model_validate(raw), approved_source_contract=False)
    statuses = {field: result.status for field, result in normalized.fields.items()}
    if "external_listing_id" in values:
        statuses["external_listing_id"] = FieldStatus.PRESENT if str(values["external_listing_id"]).strip() else FieldStatus.INVALID
    if "source" in values:
        statuses["source"] = FieldStatus.PRESENT if isinstance(values["source"], str) and values["source"].strip() else FieldStatus.INVALID
    return statuses


def _integrity(draft: DraftListing) -> str:
    key = settings.CONVERSATION_DRAFT_SIGNING_KEY.encode("utf-8")
    if not key:
        raise ProviderConfigurationError("CONVERSATION_DRAFT_SIGNING_KEY is required")
    payload = json.dumps({"conversation_id": str(draft.conversation_id), "revision": draft.revision, "values": draft.values, "statuses": {key: value.value for key, value in draft.statuses.items()}, "field_sources": draft.field_sources}, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _signed(draft: DraftListing) -> DraftListing:
    return draft.model_copy(update={"integrity": _integrity(draft)})


def _verify_prior(draft: DraftListing) -> None:
    if draft.revision > 0 and not draft.integrity:
        raise ValueError("draft integrity is missing")
    if draft.revision > 0 and not hmac.compare_digest(draft.integrity, _integrity(draft)):
        raise ValueError("draft integrity is invalid")


def _required_issue(draft: DraftListing) -> tuple[str, str] | None:
    for field, question in (
        ("property_address", "What is the full property address or location?"),
        ("monthly_rent_sgd", "What is the monthly rent in SGD per month?"),
    ):
        if draft.statuses.get(field) != FieldStatus.PRESENT:
            return field, question
    return None


def _summary(draft: DraftListing) -> dict[str, Any]:
    return {field: draft.values[field] for field in CONVERSATION_FIELDS if draft.statuses.get(field) == FieldStatus.PRESENT}


def _apply_extraction(prior: DraftListing, extraction: ExtractionEnvelope, turn_revision: int) -> DraftListing:
    values = dict(prior.values)
    sources = dict(prior.field_sources)
    for field, value in extraction.updates.items():
        values[field] = value
        sources[field] = turn_revision
    statuses = _status_map(values)
    for field in extraction.ambiguous_fields:
        statuses[field] = FieldStatus.AMBIGUOUS
    for field in extraction.invalid_fields:
        statuses[field] = FieldStatus.INVALID
    return _signed(DraftListing(
        conversation_id=prior.conversation_id,
        revision=prior.revision + 1,
        values=values,
        statuses=statuses,
        field_sources=sources,
    ))


def _request_for(draft: DraftListing) -> NormalizeListingRequest:
    try:
        source_id = UUID(settings.CONVERSATIONAL_INTAKE_SOURCE_ID.strip())
    except (ValueError, AttributeError) as exc:
        raise ProviderConfigurationError("CONVERSATIONAL_INTAKE_SOURCE_ID is required") from exc
    fields = {field: draft.values.get(field) for field in NORMALIZATION_FIELDS}
    return NormalizeListingRequest(
        source_id=source_id,
        source_provenance="user_provided",
        external_listing_id=draft.values.get("external_listing_id"),
        observed_at=datetime.now(UTC),
        fields=RawListingFields.model_validate(fields),
    )


def process_turn(session: Session, request: ConversationTurnRequest, provider: ExtractionProvider) -> ConversationTurnResponse:
    prior = request.draft or empty_draft(request.conversation_id)
    if prior.conversation_id != request.conversation_id or request.turn_revision <= prior.revision:
        raise ValueError("stale conversation draft revision")
    _verify_prior(prior)
    extraction = provider.extract(request.message)
    draft = _apply_extraction(prior, extraction, request.turn_revision)
    issue = _required_issue(draft)
    if issue is not None:
        return ConversationTurnResponse(action="FOLLOW_UP", draft=draft, question=issue[1], summary=_summary(draft))
    explicit_confirmation = request.confirm or request.message.strip().lower() in {"save", "保存", "confirm", "确认"}
    if not explicit_confirmation:
        return ConversationTurnResponse(action="CONFIRMATION", draft=draft, summary=_summary(draft))
    result = normalize_single_listing(session, _request_for(draft))
    if result.outcome == OverallOutcome.REJECTED:
        return ConversationTurnResponse(action="VALIDATION_ERROR", draft=draft, summary=_summary(draft), result=result, error_code="INTAKE.VALIDATION_REJECTED")
    return ConversationTurnResponse(action="SAVED", draft=draft, summary=_summary(draft), result=result)
