"""Owned explicit feedback; never writes preference facts or account memory."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.domain.listing_feedback import (
    ListingFeedbackRequest,
    RejectedCandidate,
    TaskFeedbackView,
)
from api.domain.preferences import (
    ListingFeedbackContext,
    ListingFeedbackNote,
    PreferenceState,
)
from api.persistence.models import ListingFeedbackEvent, UserTask


class FeedbackNotFoundError(LookupError):
    pass


class FeedbackConflictError(RuntimeError):
    pass


class FeedbackLimitError(ValueError):
    pass


class ListingFeedbackService:
    def __init__(self, session: Session):
        self.session = session

    def _task(self, owner: str, task_id: UUID, *, lock=False):
        query = select(UserTask).where(
            UserTask.id == task_id, UserTask.user_id == owner
        )
        task = self.session.scalar(query.with_for_update() if lock else query)
        if (
            task is None
            or task.task_type != "find_home"
            or (task.is_guest and task.retention_expires_at <= datetime.now(UTC))
        ):
            raise FeedbackNotFoundError
        if lock and task.status != "active":
            raise FeedbackConflictError
        return task

    def _latest(self, task_id, listing_id):
        return self.session.scalar(
            select(ListingFeedbackEvent)
            .where(
                ListingFeedbackEvent.task_id == task_id,
                ListingFeedbackEvent.listing_id == listing_id,
            )
            .order_by(ListingFeedbackEvent.feedback_revision.desc())
            .limit(1)
        )

    def view(self, owner: str, task_id: UUID):
        task = self._task(owner, task_id)
        context = PreferenceState.model_validate(
            task.preference_state or {}
        ).consultation.listing_feedback
        rows = (
            self.session.scalars(
                select(ListingFeedbackEvent)
                .where(
                    ListingFeedbackEvent.task_id == task_id,
                    ListingFeedbackEvent.listing_id.in_((*context.rejected_listing_ids, *context.liked_listing_ids)),
                )
                .distinct(ListingFeedbackEvent.listing_id)
                .order_by(
                    ListingFeedbackEvent.listing_id,
                    ListingFeedbackEvent.feedback_revision.desc(),
                )
            ).all()
            if context.rejected_listing_ids or context.liked_listing_ids
            else ()
        )
        return TaskFeedbackView(
            task_id=task.id,
            preference_revision=task.preference_revision,
            feedback_revision=context.revision,
            rejected=tuple(
                RejectedCandidate(
                    listing_id=row.listing_id,
                    source_title=row.source_title,
                    reason=row.reason,
                    updated_at=row.created_at,
                )
                for row in rows if row.listing_id in context.rejected_listing_ids
            ),
            liked=tuple(
                RejectedCandidate(listing_id=row.listing_id, source_title=row.source_title,
                    reason=row.reason, updated_at=row.created_at)
                for row in rows if row.listing_id in context.liked_listing_ids
            ),
        )

    def apply(self, owner: str, task_id: UUID, request: ListingFeedbackRequest, *, historical_rejection=False):
        task = self._task(owner, task_id, lock=True)
        digest = hashlib.sha256(
            json.dumps(
                request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        prior = self.session.scalar(
            select(ListingFeedbackEvent).where(
                ListingFeedbackEvent.task_id == task_id,
                ListingFeedbackEvent.client_request_id == request.client_request_id,
            )
        )
        if prior:
            if prior.request_hash != digest:
                raise FeedbackConflictError
            return self.view(owner, task_id).model_copy(
                update={"replayed": True, "applied_revision": prior.feedback_revision}
            )
        state = PreferenceState.model_validate(task.preference_state or {})
        context = state.consultation.listing_feedback
        if (
            task.preference_revision != request.expected_preference_revision
            or context.revision != request.expected_feedback_revision
        ):
            raise FeedbackConflictError
        rejected = set(context.rejected_listing_ids)
        liked = set(context.liked_listing_ids)
        previous = (
            self._latest(task_id, request.listing_id) if context.revision else None
        )
        if request.action in {"reject", "like"}:
            from api.services.recommendations import RecommendationService
            from api.services.rental_preferences import RentalPreferenceNotFoundError

            try:
                if historical_rejection:
                    from api.domain.recommendations import RecommendationExperience
                    from api.persistence.models import RentalRecommendationSnapshot
                    from api.services.conversation_context import (
                        displayed_historical_rows,
                    )
                    stored = self.session.scalar(select(RentalRecommendationSnapshot).where(
                        RentalRecommendationSnapshot.id == request.source_snapshot_id,
                        RentalRecommendationSnapshot.task_id == task_id))
                    if (request.action != 'reject' or stored is None
                            or str(request.listing_id) not in {r['listing_id'] for r in
                                displayed_historical_rows({'recommendation': stored.response_payload})}):
                        raise FeedbackNotFoundError
                    current = RecommendationExperience.model_validate(stored.response_payload)
                else:
                    current = RecommendationService(self.session).current(
                    user_id=owner, task_id=task_id
                )
            except RentalPreferenceNotFoundError:
                raise FeedbackConflictError from None
            if (
                current.binding.task_id != task_id
                or not historical_rejection and (current.binding.preference_revision != task.preference_revision
                    or current.binding.feedback_revision != context.revision)
                or current.binding.owner_scope != owner
            ):
                raise FeedbackConflictError
            if current.binding.snapshot_id != request.source_snapshot_id:
                raise FeedbackNotFoundError
            if not historical_rejection and (
                current.binding.context_current is False
                or current.binding.expires_at is None
                or current.binding.expires_at <= datetime.now(UTC)
                or current.advisor is None
            ):
                raise FeedbackConflictError
            listing = next(
                (
                    v
                    for v in current.search_result.listings
                    if v.listing_id == request.listing_id
                ),
                None,
            )
            if listing is None:
                raise FeedbackNotFoundError
            target = rejected if request.action == "reject" else liked
            if request.listing_id not in target and len(target) >= 200:
                raise FeedbackLimitError
            target.add(request.listing_id)
            (liked if request.action == "reject" else rejected).discard(request.listing_id)
            title = (listing.title or "Historical listing")[:400]
            snapshot_id = current.binding.snapshot_id
        else:
            target = liked if request.action == "unlike" else rejected
            if request.action == "explain":
                target = rejected | liked
            if request.listing_id not in target or previous is None:
                raise FeedbackNotFoundError
            title = previous.source_title
            snapshot_id = previous.source_snapshot_id
            if request.action == "restore":
                rejected.remove(request.listing_id)
            elif request.action == "unlike":
                liked.remove(request.listing_id)
        notes = [n for n in context.notes if n.listing_id != request.listing_id]
        if request.listing_id in rejected | liked:
            notes.append(ListingFeedbackNote(listing_id=request.listing_id,
                disposition="rejected" if request.listing_id in rejected else "liked",
                source_title=title, reason=request.reason))
        next_context = ListingFeedbackContext(
            revision=context.revision + 1,
            rejected_listing_ids=tuple(sorted(rejected, key=str)),
            liked_listing_ids=tuple(sorted(liked, key=str)),
            notes=tuple(notes[-200:]),
        )
        # Consultation context is distinct from PreferenceState.values and its
        # accepted-turn revision. Keep all fact evidence and turn fences intact.
        task.preference_state = state.model_copy(
            update={
                "consultation": state.consultation.model_copy(
                    update={"listing_feedback": next_context}
                )
            }
        ).model_dump(mode="json")
        task.revision += 1
        task.last_activity_at = datetime.now(UTC)
        event = ListingFeedbackEvent(
            task_id=task_id,
            listing_id=request.listing_id,
            source_snapshot_id=snapshot_id,
            client_request_id=request.client_request_id,
            request_hash=digest,
            feedback_revision=next_context.revision,
            action=request.action,
            is_rejected=request.listing_id in rejected,
            reason=request.reason,
            source_title=title,
            actor_user_id=owner,
        )
        self.session.add(event)
        self.session.flush()
        return self.view(owner, task_id).model_copy(
            update={"applied_revision": next_context.revision}
        )
