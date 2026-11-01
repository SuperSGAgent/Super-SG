"""Read-only backend comparison over owned tasks and current public projections."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.advisor_facts import preference_facts
from api.domain.candidate_evaluation import evaluate_candidate
from api.domain.preferences import PreferenceState
from api.persistence.models import ListingSearchDocument, UserTask
from api.services.rental_candidate_evidence import load_candidate_evidence
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
)
from api.services.rental_search import search_request_for_preferences
from api.services.search import _projection_metadata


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
    request = search_request_for_preferences(state, infer_legacy_evidence=False)
    now = datetime.now(UTC)
    evaluations = []
    for document in sorted(documents, key=lambda d: str(d.listing_id)):
        from api.domain.rental_decision import (
            CandidateAssessmentContext,
            assess_candidate,
            assessment_input,
        )
        assessed = assess_candidate(assessment_input(document).model_copy(update={"advisor_evidence": raw[document.listing_id],
            "canonical_owner_monthly_source": getattr(session, "info", {}).get("canonical_owner_monthly_sources", {}).get(document.listing_id)}),
            CandidateAssessmentContext(state=state, catalog_revision=catalog, owner_id=str(owner), task_id=str(task_id),
                criteria=request.criteria, requested_rental_mode=request.rental_mode))
        evaluations.append(
            evaluate_candidate(
                listing_id=document.listing_id,
                preferences=facts,
                facts={},
                catalog_revision=catalog,
                as_of=now,
                candidate_assessment=assessed,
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
