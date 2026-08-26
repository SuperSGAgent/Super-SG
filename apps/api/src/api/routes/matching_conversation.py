from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.domain.matching import MatchingTurnRequest, MatchingTurnResponse
from api.persistence.session import SessionFactory
from api.providers.extraction import configured_extraction_provider
from api.providers.requirements import RequirementProvider
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services.matching import process_matching_turn

router = APIRouter(prefix="/api/v1", tags=["matching-conversation"])

def matching_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session

@router.post("/rentals/conversation", response_model=MatchingTurnResponse)
def matching_conversation(request: MatchingTurnRequest, _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)], session: Annotated[Session, Depends(matching_session)]) -> MatchingTurnResponse:
    try:
        response = process_matching_turn(session, request, RequirementProvider(configured_extraction_provider()))
        session.rollback()
        return response
    except HTTPException:
        raise
    except ValueError as exc:
        if "stale" in str(exc).lower() or "replayed" in str(exc).lower():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "MATCHING.STALE_TURN"}) from exc
        session.rollback()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail={"code": "MATCHING.PROVIDER_OR_SEARCH_FAILED"}) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail={"code": "MATCHING.PROVIDER_OR_SEARCH_FAILED"}) from exc
