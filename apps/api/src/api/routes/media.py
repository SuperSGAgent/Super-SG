from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import SQLAlchemyError

from api.domain.media import MediaError, MediaReadRequest, MediaReadResult
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, verify_access_token
from api.services.media import read_media_urls

router = APIRouter(prefix="/api/v1/media", tags=["media"])


@router.post("/read-urls", response_model=MediaReadResult)
def read_urls(
    request: MediaReadRequest,
    response: Response,
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
) -> MediaReadResult:
    response.headers["Cache-Control"] = "no-store"
    try:
        with SessionFactory() as session:
            return read_media_urls(session, principal, request)
    except MediaError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail={"code": exc.code}
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail={"code": "MEDIA.UNAVAILABLE"}
        ) from exc
