from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.conversation import (
    ConversationTurnRequest,
    ConversationTurnResponse,
)
from api.persistence.session import SessionFactory
from api.providers.extraction import (
    MalformedExtractionError,
    ProviderConfigurationError,
    ProviderRequestError,
    configured_extraction_provider,
)
from api.security.auth import AuthenticatedPrincipal, authorize_listing_intake
from api.services.conversation import process_turn

router = APIRouter(prefix="/api/v1", tags=["listing-conversation"])


def conversation_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.post("/listings/conversation", response_model=ConversationTurnResponse)
def listing_conversation(
    request: ConversationTurnRequest,
    _principal: Annotated[AuthenticatedPrincipal, Depends(authorize_listing_intake)],
    session: Annotated[Session, Depends(conversation_session)],
) -> ConversationTurnResponse:
    try:
        response = process_turn(session, request, configured_extraction_provider())
        if response.action == "SAVED":
            session.commit()
        else:
            session.rollback()
        return response
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "CONVERSATION.STALE_DRAFT"}) from exc
    except ProviderConfigurationError as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail={"code": "CONVERSATION.PROVIDER_NOT_CONFIGURED"}) from exc
    except MalformedExtractionError as exc:
        session.rollback()
        raise HTTPException(status_code=502, detail={"code": "CONVERSATION.PROVIDER_INVALID_OUTPUT"}) from exc
    except ProviderRequestError as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail={"code": "CONVERSATION.PROVIDER_UNAVAILABLE"}) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "INTAKE.CONFLICT"}) from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail={"code": "INTAKE.PERSISTENCE_FAILED"}) from exc
