from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from api.domain.capability_conversation import CapabilityMessage
from api.llm.contracts import LLMRuntimeError
from api.llm.runtime import AgentRuntime, http_status_for
from api.modules.registry import independent_modules
from api.persistence.models import UserTask
from api.persistence.session import SessionFactory
from api.platform.capabilities import CapabilityUnavailable
from api.platform.workflow_contracts import WorkflowConflictError
from api.security.auth import AuthenticatedPrincipal, verify_access_token
from api.services.capability_conversations import CapabilityConflict

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.post("/{task_id}/turns")
def capability_chat(task_id: UUID, request: CapabilityMessage,
                    principal: Annotated[AuthenticatedPrincipal, Depends(verify_access_token)]):
    try:
        with SessionFactory() as session:
            task_type = session.scalar(select(UserTask.task_type).where(
                UserTask.id == task_id, UserTask.user_id == principal.subject))
            if task_type is None:
                raise LookupError
        registry = independent_modules()
        module = registry.for_task(task_type, enabled=set(registry.modules))
        return module.run_turn(session_factory=SessionFactory, runtime_class=AgentRuntime,
            principal=principal, task_id=task_id, request=request, module=module)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "USER_TASK.NOT_FOUND"}) from exc
    except (CapabilityConflict, CapabilityUnavailable, WorkflowConflictError) as exc:
        raise HTTPException(status_code=409, detail={"code": str(exc) or "CAPABILITY.CONFLICT"}) from exc
    except LLMRuntimeError as exc:
        raise HTTPException(status_code=http_status_for(exc), detail={"code": exc.code.value}) from exc
