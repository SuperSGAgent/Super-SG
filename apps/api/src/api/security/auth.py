from dataclasses import dataclass
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from api.config import settings

bearer_scheme = HTTPBearer(auto_error=False)
_jwks_clients: dict[str, PyJWKClient] = {}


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


def _verification_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"code": "AUTH.VERIFICATION_UNAVAILABLE"},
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
    )
    if not all(value.strip() for value in configuration) or (
        settings.JWT_SIGNATURE_ALGORITHM.strip().lower() == "none"
    ):
        raise _verification_unavailable()

    return principal_from_token(credentials.credentials)


def principal_from_token(token: str) -> AuthenticatedPrincipal:
    """Verify an access token without coupling callers to HTTP bearer parsing."""
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        if algorithm == settings.JWT_SIGNATURE_ALGORITHM:
            if not settings.JWT_VERIFICATION_KEY.strip():
                raise _verification_unavailable()
            key = settings.JWT_VERIFICATION_KEY
        elif algorithm in {"ES256", "RS256"}:
            issuer = settings.JWT_TRUSTED_ISSUER.rstrip("/")
            jwks_url = f"{issuer}/.well-known/jwks.json"
            client = _jwks_clients.setdefault(jwks_url, PyJWKClient(jwks_url, cache_keys=True))
            key = client.get_signing_key_from_jwt(token).key
        else:
            raise _authentication_error("AUTH.INVALID_TOKEN")
        claims = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience=settings.JWT_TRUSTED_AUDIENCE,
            issuer=settings.JWT_TRUSTED_ISSUER,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
    except HTTPException:
        raise
    except (jwt.PyJWTError, OSError, ValueError) as exc:
        raise _authentication_error("AUTH.INVALID_TOKEN") from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise _authentication_error("AUTH.INVALID_TOKEN")
    return AuthenticatedPrincipal(subject=subject, claims=claims)


def _permissions(claims: dict[str, Any]) -> set[str]:
    permissions = claims.get("permissions", ())
    if isinstance(permissions, str):
        result = set(permissions.split())
    elif isinstance(permissions, list) and all(
        isinstance(permission, str) for permission in permissions
    ):
        result = set(permissions)
    else:
        result = set()

    administrator_permissions = {
        settings.LISTING_ACQUIRE_PERMISSION.strip(),
        settings.LISTING_REVIEW_PERMISSION.strip(),
        settings.ADMIN_DATA_PERMISSION.strip(),
        settings.ADMIN_MODEL_PERMISSION.strip(),
        settings.ADMIN_RELEASE_PERMISSION.strip(),
        settings.ADMIN_AUDIT_PERMISSION.strip(),
    }
    # app_metadata is server-controlled and signed; user_metadata is editable
    # by the account and must NEVER be an authorization source.
    metadata = claims.get("app_metadata")
    granted = metadata.get("permissions") if isinstance(metadata, dict) else None
    if (
        claims.get("role") == "authenticated"
        and claims.get("is_anonymous") is not True
        and isinstance(granted, list)
        and all(isinstance(p, str) for p in granted)
    ):
        result.update(set(granted) & administrator_permissions)
    if claims.get("is_anonymous") is True:
        result.difference_update(administrator_permissions)

    # Supabase Auth signs these claims with the same trusted issuer/key. Keep
    # administrator permissions explicit while deriving only bounded user
    # capabilities from the authenticated role.
    if claims.get("role") == "authenticated":
        result.add(settings.LISTING_SEARCH_PERMISSION.strip())
        if claims.get("is_anonymous") is not True:
            result.update({"journey:read", "secondhand:read"})
        if claims.get("is_anonymous") is not True:
            result.update(
                {
                    settings.SHORTLIST_PERMISSION.strip(),
                    settings.LISTING_INTAKE_PERMISSION.strip(),
                    settings.LISTING_SCREENING_PERMISSION.strip(),
                }
            )
    return {permission for permission in result if permission}


def is_anonymous_principal(principal: AuthenticatedPrincipal) -> bool:
    return principal.claims.get("role") == "authenticated" and principal.claims.get(
        "is_anonymous"
    ) is True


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
