"""Read-only conversational admission, using the actual owned release resolver.

Configuration readiness is not an upstream health or business-success claim.
No model request, task creation, credential disclosure or new grant occurs here.
"""
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from api.config import settings
from api.llm.contracts import LLMErrorCode, LLMRuntimeError
from api.llm.releases import resolve_agent_release, resolve_agent_release_plan


class RentalConversationAccess(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    available: bool
    code: str | None = None
    sign_in_required: bool = False


def rental_conversation_access(session: Session, *, user_id: str,
                               is_guest: bool, task_id: UUID | None = None):
    try:
        if task_id is not None:
            selection = resolve_agent_release_plan(session, user_id=user_id, task_id=task_id)
            if getattr(selection, "rollout_id", None) is not None:
                return RentalConversationAccess(available=False, code="ROLLOUT.CONVERSATION_MIGRATION_REQUIRED")
            release = selection.served
        else:
            release = resolve_agent_release(session, user_id=user_id, task_id=None)
        endpoint = release.primary
        if endpoint.capabilities.get("chatgpt_plan"):
            from api.llm.chatgpt_plan import (
                assert_membership_configured,
                assert_membership_credentials_ready,
            )
            assert_membership_configured(endpoint)
            assert_membership_credentials_ready()
            configured = True
        else:
            configured = bool(endpoint.base_url and (not endpoint.api_key_env or endpoint.api_key))
        if not configured:
            raise LLMRuntimeError(LLMErrorCode.NOT_CONFIGURED)
        return RentalConversationAccess(available=True)
    except LLMRuntimeError as exc:
        sign_in = bool(is_guest and settings.CHATGPT_PLAN_LOCAL_ENABLED
            and settings.CHATGPT_PLAN_TEST_USER_ID
            and exc.code == LLMErrorCode.NOT_CONFIGURED)
        return RentalConversationAccess(available=False,
            code="RENTAL.SIGN_IN_REQUIRED" if sign_in else exc.code.value,
            sign_in_required=sign_in)
