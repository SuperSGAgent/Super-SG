from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.search import ListingSearchRequest, ListingSearchResult
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services.search import (
    SearchCursorError,
    SearchCursorStaleError,
    search_listings,
)

router = APIRouter(prefix="/api/v1", tags=["listing-search"])


def search_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.post("/listings/search", response_model=ListingSearchResult)
def search_listing(
    request: ListingSearchRequest,
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_search)],
    session: Annotated[Session, Depends(search_session)],
) -> ListingSearchResult:
    try:
        result = search_listings(session, request)
        session.rollback()
        return result
    except SearchCursorStaleError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "SEARCH.CURSOR_STALE", "message": str(exc)},
        ) from exc
    except SearchCursorError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "SEARCH.CURSOR_INVALID", "message": str(exc)},
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"code": "SEARCH.READ_FAILED"}) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SEARCH.INTERNAL_ERROR"},
        ) from exc
