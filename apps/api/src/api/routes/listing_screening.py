from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import TypeAdapter
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.screening import ScreeningResult, ScreenListingRequest
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_screening
from api.services.screening import screen_single_listing

router = APIRouter(prefix="/api/v1", tags=["listing-screening"])
result_adapter = TypeAdapter(ScreeningResult)


def screening_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.post("/listings/screen", response_model=ScreeningResult)
def screen_listing(
    request: ScreenListingRequest,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(authorize_listing_screening)
    ],
    session: Annotated[Session, Depends(screening_session)],
) -> ScreeningResult:
    try:
        result = screen_single_listing(session, request)
        # Bound serialization failures before returning and end the read transaction.
        result_adapter.dump_json(result)
        session.rollback()
        return result
    except ValueError as exc:
        session.rollback()
        if str(exc) in {
            "listing not found",
            "observation not found for requested listing",
        }:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "SCREENING.SNAPSHOT_NOT_FOUND"},
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SCREENING.INTERNAL_ERROR"},
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SCREENING.READ_FAILED"},
        ) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SCREENING.INTERNAL_ERROR"},
        ) from exc
