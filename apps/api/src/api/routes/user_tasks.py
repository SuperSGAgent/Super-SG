from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.domain.conversation_progress import ConversationProgress
from api.domain.user_tasks import (
    TaskStatus,
    TaskType,
    UserTaskCreate,
    UserTaskItem,
    UserTaskList,
    UserTaskUpdate,
)
from api.persistence.session import SessionFactory
from api.security.auth import (
    AuthenticatedPrincipal,
    is_anonymous_principal,
    verify_access_token,
)
from api.services.user_tasks import (
    UserTaskNotFoundError,
    UserTaskRevisionConflictError,
    UserTaskService,
)

router = APIRouter(prefix="/api/v1/user-tasks", tags=["user-tasks"])


def user_task_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@router.post("", response_model=UserTaskItem, status_code=status.HTTP_201_CREATED)
def create_user_task(
    request: UserTaskCreate,
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    session: Annotated[Session, Depends(user_task_session)],
) -> UserTaskItem:
    try:
        item = UserTaskService(session).create(
            principal.subject, request, is_guest=is_anonymous_principal(principal)
        )
        session.commit()
        return item
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "USER_TASK.CREATE_FAILED"},
        )


@router.get("", response_model=UserTaskList)
def list_user_tasks(
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    session: Annotated[Session, Depends(user_task_session)],
    task_type: Annotated[TaskType | None, Query()] = None,
    task_status: Annotated[TaskStatus | None, Query(alias="status")] = None,
) -> UserTaskList:
    try:
        result = UserTaskService(session).list_for_user(
            principal.subject, task_type=task_type, status=task_status
        )
        session.rollback()
        return result
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "USER_TASK.LIST_FAILED"},
        )


@router.get("/{task_id}", response_model=UserTaskItem)
def get_user_task(
    task_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    session: Annotated[Session, Depends(user_task_session)],
) -> UserTaskItem:
    try:
        result = UserTaskService(session).get(principal.subject, task_id)
        session.rollback()
        return result
    except UserTaskNotFoundError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_TASK.NOT_FOUND"},
        )


@router.put("/{task_id}", response_model=UserTaskItem)
def update_user_task(
    task_id: UUID,
    request: UserTaskUpdate,
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    session: Annotated[Session, Depends(user_task_session)],
) -> UserTaskItem:
    try:
        item = UserTaskService(session).update(principal.subject, task_id, request)
        session.commit()
        return item
    except UserTaskNotFoundError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "USER_TASK.NOT_FOUND"},
        )
    except UserTaskRevisionConflictError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "USER_TASK.REVISION_CONFLICT"},
        )
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "USER_TASK.UPDATE_FAILED"},
        )


@router.get("/{task_id}/conversation-progress", response_model=ConversationProgress)
def get_conversation_progress(
    task_id: UUID,
    response: Response,
    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)],
    session: Annotated[Session, Depends(user_task_session)],
    client_message_id: Annotated[str, Query(min_length=1, max_length=128)],
):
    from api.services.conversation_progress import conversation_progress
    response.headers["Cache-Control"] = "private, no-store"
    try:
        result = conversation_progress(session, user_id=principal.subject,
            task_id=task_id, client_message_id=client_message_id)
        session.rollback()
        return result
    except UserTaskNotFoundError:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}) from None
