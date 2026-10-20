from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.renter_memory import ForgetRequest, MemoryView, RememberRequest
from api.routes.user_tasks import user_task_session
from api.security.auth import (
    AuthenticatedPrincipal,
    is_anonymous_principal,
    verify_access_token,
)
from api.services.renter_memory import (
    MemoryConflictError,
    MemorySourceInvalidError,
    MemorySourceNotFoundError,
    RenterMemoryService,
)

router = APIRouter(prefix="/api/v1/renter-memory", tags=["renter-memory"])


def account(principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)]):
    if is_anonymous_principal(principal):
        raise HTTPException(403, detail={"code": "MEMORY.ACCOUNT_REQUIRED"})
    return principal.subject


Owner = Annotated[str, Depends(account)]
Database = Annotated[Session, Depends(user_task_session)]


def execute(session, operation, *, write=False):
    try:
        result = operation()
        if write:
            session.commit()
        else:
            session.rollback()
        return result
    except MemorySourceNotFoundError:
        session.rollback()
        raise HTTPException(404, detail={"code": "MEMORY.SOURCE_NOT_FOUND"})
    except MemoryConflictError:
        session.rollback()
        raise HTTPException(409, detail={"code": "MEMORY.REVISION_CONFLICT"})
    except MemorySourceInvalidError:
        session.rollback()
        raise HTTPException(422, detail={"code": "MEMORY.SOURCE_NOT_ELIGIBLE"})
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(500, detail={"code": "MEMORY.UNAVAILABLE"})


@router.get("", response_model=MemoryView)
def view_memory(owner: Owner, session: Database, task_id: UUID | None = None):
    return execute(session, lambda: RenterMemoryService(session).view(owner, task_id))


@router.put("", response_model=MemoryView)
def remember(request: RememberRequest, owner: Owner, session: Database):
    return execute(
        session,
        lambda: RenterMemoryService(session).remember(owner, request),
        write=True,
    )


@router.post("/forget", response_model=MemoryView)
def forget(request: ForgetRequest, owner: Owner, session: Database):
    return execute(
        session, lambda: RenterMemoryService(session).forget(owner, request), write=True
    )
