"""Read-only backend comparison over owned tasks and current public projections."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.advisor_facts import preference_facts
from api.domain.candidate_evaluation import ListingFactEvidence, evaluate_candidate
from api.domain.preferences import PreferenceState
from api.persistence.models import ListingSearchDocument, UserTask
from api.services.rental_candidate_evidence import load_candidate_evidence
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
)
from api.services.search import _projection_metadata, _projection_snapshot


def evaluate_task_candidates(
    session: Session,
    *,
    owner: str,
    task_id: UUID,
    expected_revision: int,
    listing_ids: tuple[UUID, ...],
):
    if not 1 <= len(listing_ids) <= 50 or len(set(listing_ids)) != len(listing_ids):
        raise ValueError("comparison requires 1–50 distinct candidate IDs")
    task = session.scalar(
        select(UserTask).where(
            UserTask.id == task_id,
            UserTask.user_id == owner,
            UserTask.task_type == "find_home",
        )
    )
    if task is None:
        raise RentalPreferenceNotFoundError
    state = PreferenceState.model_validate(task.preference_state)
    if (
        task.preference_revision != expected_revision
        or state.revision != expected_revision
    ):
        raise RentalPreferenceRevisionConflictError
    documents = session.scalars(
        select(ListingSearchDocument).where(
            ListingSearchDocument.listing_id.in_(listing_ids),
            ListingSearchDocument.lifecycle_status == "active",
            ListingSearchDocument.publication_status == "published",
        )
    ).all()
    if len(documents) != len(listing_ids):
        raise RentalPreferenceNotFoundError
    catalog = _projection_metadata(session).catalog_revision
    raw = load_candidate_evidence(session, documents)
    facts = preference_facts(state)
    now = datetime.now(UTC)
    evaluations = []
    for document in sorted(documents, key=lambda d: str(d.listing_id)):
        normalized = _projection_snapshot(document)
        evidence = {
            field: ListingFactEvidence(
                value=item.normalized_value,
                status=item.field_status.value.lower(),
                reference=f"observation:{document.observation_id}:{field}",
                revision=str(document.observation_id),
                observed_at=document.source_updated_at,
            )
            for field, item in normalized.evidence.items()
        }
        for field, value in (
            (
                "rental_mode",
                "shared" if document.listing_type == "room" else "whole_unit",
            ),
            ("rental.privacy", raw[document.listing_id].privacy),
        ):
            scope = raw[document.listing_id].source_scope.value
            if field == "rental_mode" and (scope == "conflict" or (
                    scope in {"room", "whole_unit"} and scope != document.listing_type)):
                value = "unknown"
            evidence[field] = ListingFactEvidence(
                value=None if value == "unknown" else value,
                status="missing" if value == "unknown" else "present",
                reference=f"observation:{document.observation_id}:{field}",
                revision=str(document.observation_id),
                observed_at=document.source_updated_at,
            )
        evaluations.append(
            evaluate_candidate(
                listing_id=document.listing_id,
                preferences=facts,
                facts=evidence,
                catalog_revision=catalog,
                as_of=now,
                listing_type="shared"
                if document.listing_type == "room"
                else "whole_unit",
            )
        )
    if _projection_metadata(session).catalog_revision != catalog:
        raise RentalPreferenceRevisionConflictError
    # Guard a concurrent preference edit without committing or mutating task state.
    current = session.scalar(
        select(UserTask.preference_revision).where(
            UserTask.id == task_id, UserTask.user_id == owner
        )
    )
    if current != expected_revision:
        raise RentalPreferenceRevisionConflictError
    return tuple(evaluations)
