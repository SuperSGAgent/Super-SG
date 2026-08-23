from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import TypeAdapter
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.normalization import (
    NormalizeListingRequest,
    NormalizeListingResult,
    OverallOutcome,
)
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_intake
from api.services.normalization import normalize_single_listing

router = APIRouter(prefix="/api/v1", tags=["listing-intake"])
result_adapter = TypeAdapter(NormalizeListingResult)


def intake_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.post("/listings/intake", response_model=NormalizeListingResult)
def intake_listing(
    request: NormalizeListingRequest,
    _principal: Annotated[
        AuthenticatedPrincipal, Depends(authorize_listing_intake)
    ],
    session: Annotated[Session, Depends(intake_session)],
) -> NormalizeListingResult:
    try:
        result = normalize_single_listing(session, request)
        if result.outcome == OverallOutcome.REJECTED:
            session.rollback()
            return result

        # Prove that the exact response can be serialized before making writes durable.
        result_adapter.dump_json(result)
        session.commit()
        return result
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INTAKE.CONFLICT"},
        ) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "INTAKE.PERSISTENCE_FAILED"},
        ) from exc
    except HTTPException:
        session.rollback()
        raise
    except Exception as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "INTAKE.INTERNAL_ERROR"},
        ) from exc
