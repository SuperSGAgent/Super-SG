from dataclasses import dataclass
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.config import settings

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    subject: str
    claims: dict[str, Any]


def _authentication_error(code: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": code},
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_access_token(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> AuthenticatedPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _authentication_error("AUTH.BEARER_REQUIRED")

    configuration = (
        settings.JWT_TRUSTED_ISSUER,
        settings.JWT_TRUSTED_AUDIENCE,
        settings.JWT_SIGNATURE_ALGORITHM,
        settings.JWT_VERIFICATION_KEY,
    )
    if not all(value.strip() for value in configuration) or (
        settings.JWT_SIGNATURE_ALGORITHM.strip().lower() == "none"
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "AUTH.VERIFICATION_UNAVAILABLE"},
        )

    try:
        claims = jwt.decode(
            credentials.credentials,
            settings.JWT_VERIFICATION_KEY,
            algorithms=[settings.JWT_SIGNATURE_ALGORITHM],
            audience=settings.JWT_TRUSTED_AUDIENCE,
            issuer=settings.JWT_TRUSTED_ISSUER,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise _authentication_error("AUTH.INVALID_TOKEN") from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise _authentication_error("AUTH.INVALID_TOKEN")
    return AuthenticatedPrincipal(subject=subject, claims=claims)


def _permissions(claims: dict[str, Any]) -> set[str]:
    permissions = claims.get("permissions", ())
    if isinstance(permissions, str):
        return set(permissions.split())
    if isinstance(permissions, list) and all(
        isinstance(permission, str) for permission in permissions
    ):
        return set(permissions)
    return set()


def permissions_for(principal: AuthenticatedPrincipal) -> set[str]:
    """Return the authenticated capability set for service-layer authorization."""
    return _permissions(principal.claims)


def authorize_listing_intake(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    required = settings.LISTING_INTAKE_PERMISSION.strip()
    if not required or required not in _permissions(principal.claims):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH.INTAKE_FORBIDDEN"},
        )
    return principal


def authorize_listing_screening(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    required = settings.LISTING_SCREENING_PERMISSION.strip()
    if not required or required not in _permissions(principal.claims):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH.SCREENING_FORBIDDEN"},
        )
    return principal


def authorize_listing_search(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    required = settings.LISTING_SEARCH_PERMISSION.strip()
    if not required or required not in _permissions(principal.claims):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "AUTH.SEARCH_FORBIDDEN"})
    return principal


def authorize_shortlist(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    required = settings.SHORTLIST_PERMISSION.strip()
    if not required or required not in _permissions(principal.claims):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "AUTH.SHORTLIST_FORBIDDEN"},
        )
    return principal


def _authorize_permission(
    principal: AuthenticatedPrincipal, required: str, code: str
) -> AuthenticatedPrincipal:
    if not required.strip() or required.strip() not in _permissions(principal.claims):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail={"code": code}
        )
    return principal


def authorize_listing_acquisition(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.LISTING_ACQUIRE_PERMISSION, "AUTH.ACQUISITION_FORBIDDEN"
    )


def authorize_listing_review(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.LISTING_REVIEW_PERMISSION, "AUTH.REVIEW_FORBIDDEN"
    )


def authorize_admin_data(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.ADMIN_DATA_PERMISSION, "AUTH.ADMIN_DATA_FORBIDDEN"
    )


def authorize_admin_model(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.ADMIN_MODEL_PERMISSION, "AUTH.ADMIN_MODEL_FORBIDDEN"
    )


def authorize_admin_release(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.ADMIN_RELEASE_PERMISSION, "AUTH.ADMIN_RELEASE_FORBIDDEN"
    )


def authorize_admin_audit(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> AuthenticatedPrincipal:
    return _authorize_permission(
        principal, settings.ADMIN_AUDIT_PERMISSION, "AUTH.ADMIN_AUDIT_FORBIDDEN"
    )
