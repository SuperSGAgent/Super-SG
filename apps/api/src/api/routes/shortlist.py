from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.shortlist import ShortlistAddRequest, ShortlistItem, ShortlistList
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_shortlist
from api.services.shortlist import ListingNotFoundError, ShortlistService

router = APIRouter(prefix="/api/v1/shortlist", tags=["shortlist"])


def shortlist_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


def _parse_user_id(principal: AuthenticatedPrincipal) -> UUID:
    try:
        return UUID(principal.subject)
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "SHORTLIST.INVALID_USER"},
        )


@router.post("", response_model=ShortlistItem, status_code=status.HTTP_200_OK)
def add_shortlist_item(
    request: ShortlistAddRequest,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_shortlist)],
    session: Annotated[Session, Depends(shortlist_session)],
) -> ShortlistItem:
    user_id = _parse_user_id(principal)
    service = ShortlistService(session)
    try:
        item = service.add(user_id, request)
        session.commit()
        return item
    except ListingNotFoundError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SHORTLIST.LISTING_NOT_FOUND"},
        )
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SHORTLIST.ADD_FAILED"},
        )


@router.delete(
    "/{listing_id}",
    response_model=ShortlistItem,
    status_code=status.HTTP_200_OK,
)
def remove_shortlist_item(
    listing_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_shortlist)],
    session: Annotated[Session, Depends(shortlist_session)],
) -> ShortlistItem:
    user_id = _parse_user_id(principal)
    service = ShortlistService(session)
    try:
        item = service.remove(user_id, listing_id)
        session.commit()
        return item
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SHORTLIST.REMOVE_FAILED"},
        )


@router.get("", response_model=ShortlistList)
def list_shortlist(
    principal: Annotated[AuthenticatedPrincipal, Depends(authorize_shortlist)],
    session: Annotated[Session, Depends(shortlist_session)],
) -> ShortlistList:
    user_id = _parse_user_id(principal)
    service = ShortlistService(session)
    try:
        result = service.list_for_user(user_id)
        session.rollback()
        return result
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "SHORTLIST.LIST_FAILED"},
        )
