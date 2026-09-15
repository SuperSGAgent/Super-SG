from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from api.domain.recommendations import RecommendationExperience
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import RentalPreferenceNotFoundError

router = APIRouter(prefix="/api/v1/recommendations", tags=["recommendations"])


@router.get("/current", response_model=RecommendationExperience)
def current_recommendation(
    task_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
) -> RecommendationExperience:
    try:
        with SessionFactory.begin() as session:
            return RecommendationService(session).current(
                user_id=principal.subject, task_id=task_id
            )
    except RentalPreferenceNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "RECOMMENDATION.NOT_FOUND"}
        ) from exc
