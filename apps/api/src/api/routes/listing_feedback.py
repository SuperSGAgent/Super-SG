from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.listing_feedback import ListingFeedbackRequest, TaskFeedbackView
from api.routes.user_tasks import user_task_session
from api.security.auth import AuthenticatedPrincipal, verify_access_token
from api.services.listing_feedback import (
    FeedbackConflictError,
    FeedbackLimitError,
    FeedbackNotFoundError,
    ListingFeedbackService,
)

router = APIRouter(prefix="/api/v1/user-tasks", tags=["listing-feedback"])
Principal = Annotated[AuthenticatedPrincipal, Depends(verify_access_token)]
Database = Annotated[Session, Depends(user_task_session)]


def execute(session, operation, *, write=False):
    try:
        value = operation()
        if write:
            session.commit()
        else:
            session.rollback()
        return value
    except FeedbackNotFoundError:
        session.rollback()
        raise HTTPException(404, detail={"code": "FEEDBACK.NOT_FOUND"})
    except FeedbackConflictError:
        session.rollback()
        raise HTTPException(409, detail={"code": "FEEDBACK.CONTEXT_CONFLICT"})
    except FeedbackLimitError:
        session.rollback()
        raise HTTPException(422, detail={"code": "FEEDBACK.LIMIT_REACHED"})
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(500, detail={"code": "FEEDBACK.UNAVAILABLE"})


@router.get("/{task_id}/listing-feedback", response_model=TaskFeedbackView)
def view_feedback(task_id: UUID, principal: Principal, session: Database):
    return execute(
        session,
        lambda: ListingFeedbackService(session).view(principal.subject, task_id),
    )


@router.post("/{task_id}/listing-feedback", response_model=TaskFeedbackView)
def apply_feedback(
    task_id: UUID,
    request: ListingFeedbackRequest,
    principal: Principal,
    session: Database,
):
    return execute(
        session,
        lambda: ListingFeedbackService(session).apply(
            principal.subject, task_id, request
        ),
        write=True,
    )
