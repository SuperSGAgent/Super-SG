from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.user_auth import GuestClaimResult, SessionProfile
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    is_anonymous_principal,
    permissions_for,
    principal_from_token,
    verify_access_token,
)
from api.services.user_auth import GuestAccountService, GuestClaimConflictError

router = APIRouter(prefix="/api/v1/auth", tags=["user-auth"])


def auth_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.get("/session", response_model=SessionProfile)
def get_session_profile(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> SessionProfile:
    guest = is_anonymous_principal(principal)
    return SessionProfile(
        user_id=principal.subject,
        is_guest=guest,
        can_save_history=not guest,
        permissions=tuple(sorted(permissions_for(principal))),
    )


@router.post("/claim-guest", response_model=GuestClaimResult)
def claim_guest_history(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    guest_token: Annotated[str, Header(alias="X-Guest-Token")],
    session: Annotated[Session, Depends(auth_session)],
) -> GuestClaimResult:
    if is_anonymous_principal(principal):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH.PERMANENT_ACCOUNT_REQUIRED"},
        )
    guest = principal_from_token(guest_token)
    if not is_anonymous_principal(guest):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH.GUEST_TOKEN_REQUIRED"},
        )
    try:
        result = GuestAccountService(session).claim(
            guest_user_id=guest.subject, account_user_id=principal.subject
        )
        session.commit()
        return result
    except GuestClaimConflictError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "AUTH.GUEST_ALREADY_CLAIMED"},
        )
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "AUTH.GUEST_CLAIM_FAILED"},
        )
