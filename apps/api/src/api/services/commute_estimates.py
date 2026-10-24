"""Conversation-to-estimation adapter; delegates execution to the existing queue."""

from datetime import UTC, datetime

from sqlalchemy import select

from api.commute.estimates import (
    DESTINATION_FIELDS,
    DISCLOSURE,
    CommuteEstimateRequest,
    CommuteEstimateResponse,
    EstimateDestination,
    estimate_scenario,
    scenario_disclosure,
)
from api.config import settings
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.enrichment.providers import OneMapAddressProvider
from api.persistence.models import AdvisorRouteBatch
from api.services.advisor_routes import AdvisorRouteService
from api.services.commutes import CommuteConflictError, CommuteService


class CommuteEstimateService:
    def __init__(self, session):
        self.session = session

    def start(
        self,
        *,
        user_id: str,
        request: CommuteEstimateRequest,
        address_provider=None,
        now=None,
    ):
        commute = CommuteService(self.session)
        task = commute._owned_task(user_id, request.task_id, lock=True)
        commute._require_revision(task, request.preference_revision)
        state = PreferenceState.model_validate(task.preference_state or {})
        if (
            task.status != "active"
            or task.task_type != "find_home"
            or request.feedback_revision != state.consultation.listing_feedback.revision
        ):
            raise CommuteConflictError(
                "active owned task and current feedback required"
            )
        anchors = tuple(
            dict.fromkeys(
                str(v.value) for v in state.values if v.field in DESTINATION_FIELDS
            )
        )
        if any(c.field in DESTINATION_FIELDS for c in state.pending_clarifications):
            return CommuteEstimateResponse(
                status="needs_destination",
                message="常去地点还存在歧义，请在对话里确认先比较哪个地点；不会用旧地点代替。",
            )
        if not anchors:
            return CommuteEstimateResponse(
                status="needs_destination",
                message="你平时经常去哪里？告诉我地点和希望多久以内即可。",
            )
        if not any(v.field == F.COMMUTE_MAX_MINUTES for v in state.values):
            return CommuteEstimateResponse(
                status="needs_minutes",
                message="希望从住处到这个常去地点，大致多久以内？",
            )
        if request.destination_text and request.destination_text not in anchors:
            raise CommuteConflictError(
                "destination must come from current renter preferences"
            )
        if len(anchors) > 1 and not request.destination_text:
            return CommuteEstimateResponse(
                status="needs_primary_destination",
                message="你提到了几个常去地点，先比较哪个？其他地点不会被当作已满足。",
                destination_options=anchors,
            )
        text = request.destination_text or anchors[0]
        service = AdvisorRouteService(self.session)
        previous = self.session.scalar(
            select(AdvisorRouteBatch).where(
                AdvisorRouteBatch.task_id == task.id,
                AdvisorRouteBatch.user_id == user_id,
                AdvisorRouteBatch.query["client_request_id"].astext
                == str(request.client_request_id),
            )
        )
        if previous:
            if (
                previous.preference_revision != request.preference_revision
                or previous.query.get("feedback_revision", 0)
                != request.feedback_revision
                or previous.query.get("estimate_destination_text") != text
            ):
                raise CommuteConflictError(
                    "estimate request identity reused with different context"
                )
            return CommuteEstimateResponse(
                status="queued",
                message=previous.query.get("estimate_disclosure", DISCLOSURE),
                batch=service.progress(previous),
            )
        # Reject explicit unsupported modes before any provider call.
        if (
            estimate_scenario(state, request, task.id, now=now or datetime.now(UTC))
            is None
        ):
            return CommuteEstimateResponse(
                status="unsupported",
                message="已保留你指定的交通方式或时段，目前不能可靠估算，不会自动改用其他方式。",
            )
        if not settings.route_provider_ready and address_provider is None:
            return CommuteEstimateResponse(
                status="unavailable",
                message="通勤服务暂不可用；仍可看房，不会编造分钟数。",
            )
        destinations = commute.current_destinations(user_id=user_id, task_id=task.id)
        destination = next(
            (
                d
                for d in destinations
                if d.raw_text == text and d.expires_at > (now or datetime.now(UTC))
            ),
            None,
        )
        if destination is None:
            destination = commute.resolve_destination(
                user_id=user_id,
                task_id=task.id,
                kind="custom",
                raw_text=text,
                preference_revision=request.preference_revision,
                provider=address_provider
                or OneMapAddressProvider(
                    token=settings.ONEMAP_SEARCH_TOKEN or settings.ONEMAP_ROUTE_TOKEN
                ),
            )
        view = EstimateDestination(
            id=destination.id,
            raw_text=destination.raw_text,
            standardized_address=destination.standardized_address,
            ambiguous=destination.ambiguous,
            candidates=destination.candidates or [],
        )
        if destination.ambiguous or destination.latitude is None:
            return CommuteEstimateResponse(
                status="needs_confirmation",
                message="这个地点有多个可能，请确认具体建筑或校区。",
                destination=view,
            )
        scenario = estimate_scenario(
            state, request, destination.id, now=now or datetime.now(UTC)
        )
        batch = service.start(user_id=user_id, request=scenario)
        # Auditable assumption metadata is not forwarded to the route provider DTO.
        batch.query = dict(batch.query) | {
            "estimate_destination_text": text,
            "estimate_disclosure": scenario_disclosure(state, scenario),
        }
        self.session.flush()
        return CommuteEstimateResponse(
            status="queued",
            message=scenario_disclosure(state, scenario),
            destination=view,
            batch=service.progress(batch),
        )
