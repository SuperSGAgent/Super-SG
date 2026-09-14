from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.config import settings
from api.llm.prompts import (
    INTENT_SYSTEM_PROMPT,
    OWNER_SYSTEM_PROMPT,
    RENTAL_SYSTEM_PROMPT,
)
from api.persistence.models import (
    AgentRelease,
    AgentReleaseAudit,
    LLMBehaviorProfile,
    LLMPolicyProfile,
    LLMProviderConfig,
    UserTask,
)
from api.persistence.session import SessionFactory
from api.security.auth import AuthenticatedPrincipal, authorize_listing_acquisition

router = APIRouter(prefix="/api/v1/admin/llm-profiles", tags=["admin-llm"])
Admin = Annotated[AuthenticatedPrincipal, Depends(authorize_listing_acquisition)]


def db_session():
    with SessionFactory() as session:
        yield session


Db = Annotated[Session, Depends(db_session)]


class LLMProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    provider_type: Literal["openai", "grok", "openai_compatible", "local"]
    base_url: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=120)
    api_key_env: str | None = Field(default=None, max_length=80)
    enabled: bool = True
    capabilities: dict[str, bool | int | None] = Field(
        default_factory=lambda: {
            "structured_output": True,
            "json_object": True,
            "json_schema": False,
            "tools": False,
            "stream": False,
            "vision": False,
            "context_window": None,
        }
    )
    data_egress_policy: Literal["configured_endpoint", "local_only"] = (
        "configured_endpoint"
    )

    @field_validator("name", "model")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("value must not be blank")
        return cleaned

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlsplit(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("base_url must be an absolute HTTP(S) URL")
        if parsed.username or parsed.password:
            raise ValueError("base_url must not include credentials")
        hostname = (parsed.hostname or "").lower()
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        allowed_hosts = {
            item.strip().lower()
            for item in settings.LLM_ALLOWED_HOSTS.split(",")
            if item.strip()
        }
        if hostname not in local_hosts and hostname not in allowed_hosts:
            raise ValueError("base_url hostname is not in LLM_ALLOWED_HOSTS")
        return cleaned

    @field_validator("api_key_env")
    @classmethod
    def validate_api_key_env(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,79}", cleaned):
            raise ValueError("api_key_env must be an uppercase environment variable")
        return cleaned

    @model_validator(mode="after")
    def require_remote_key_reference(self) -> LLMProfileInput:
        if self.provider_type in {"openai", "grok"} and not self.api_key_env:
            raise ValueError("remote providers require api_key_env")
        hostname = (urlsplit(self.base_url).hostname or "").lower()
        if self.data_egress_policy == "local_only" and hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("local_only profiles must use a loopback endpoint")
        return self


def _key_configured(name: str | None) -> bool:
    return bool(name and (getattr(settings, name, "") or os.getenv(name)))


def _response(profile: LLMProviderConfig) -> dict[str, object]:
    return {
        "id": str(profile.id),
        "name": profile.name,
        "provider_type": profile.provider_type,
        "base_url": profile.base_url,
        "model": profile.model,
        "api_key_env": profile.api_key_env,
        "key_configured": _key_configured(profile.api_key_env),
        "enabled": profile.enabled,
        "capabilities": dict(profile.capabilities or {}),
        "data_egress_policy": profile.data_egress_policy,
        "is_active": profile.is_active,
        "created_by": profile.created_by,
        "updated_by": profile.updated_by,
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


@router.get("")
def list_profiles(_principal: Admin, session: Db) -> list[dict[str, object]]:
    profiles = session.scalars(
        select(LLMProviderConfig).order_by(
            LLMProviderConfig.is_active.desc(), LLMProviderConfig.name
        )
    ).all()
    return [_response(profile) for profile in profiles]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_profile(
    command: LLMProfileInput, principal: Admin, session: Db
) -> dict[str, object]:
    profile = LLMProviderConfig(
        **command.model_dump(),
        created_by=principal.subject,
        updated_by=principal.subject,
        is_active=False,
    )
    session.add(profile)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=409, detail={"code": "LLM.PROFILE_NAME_CONFLICT"}
        ) from exc
    session.refresh(profile)
    return _response(profile)


@router.put("/{profile_id}")
def update_profile(
    profile_id: uuid.UUID, command: LLMProfileInput, principal: Admin, session: Db
) -> dict[str, object]:
    profile = session.get(LLMProviderConfig, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "LLM.PROFILE_NOT_FOUND"})
    for field, value in command.model_dump().items():
        setattr(profile, field, value)
    profile.updated_by = principal.subject
    if not profile.enabled:
        profile.is_active = False
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=409, detail={"code": "LLM.PROFILE_NAME_CONFLICT"}
        ) from exc
    session.refresh(profile)
    return _response(profile)


@router.post("/{profile_id}/activate")
def activate_profile(
    profile_id: uuid.UUID, principal: Admin, session: Db
) -> dict[str, object]:
    profile = session.get(LLMProviderConfig, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "LLM.PROFILE_NOT_FOUND"})
    if not profile.enabled:
        raise HTTPException(status_code=409, detail={"code": "LLM.PROFILE_DISABLED"})
    if profile.api_key_env and not _key_configured(profile.api_key_env):
        raise HTTPException(status_code=409, detail={"code": "LLM.API_KEY_MISSING"})
    session.execute(update(LLMProviderConfig).values(is_active=False))
    profile.is_active = True
    profile.updated_by = principal.subject
    session.commit()
    session.refresh(profile)
    return _response(profile)


class BehaviorProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    prompts: dict[Literal["intent", "rental_intake", "owner_intake"], str] = Field(
        default_factory=dict
    )
    language: str = Field(default="user_language", max_length=40)
    tone: str = Field(default="professional_concise", max_length=80)
    knowledge_version: str = Field(default="rental-domain-v1", max_length=80)
    additional_instructions: str = Field(default="", max_length=4000)


class PolicyProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    allowed_roles: list[Literal["intent", "rental_intake", "owner_intake"]] = Field(
        min_length=1
    )
    max_calls_per_turn: int = Field(default=1, ge=1, le=4)
    max_tool_calls_per_turn: int = Field(default=4, ge=1, le=16)
    max_output_tokens: int = Field(default=800, ge=100, le=4000)
    fallback_on: list[
        Literal["LLM.TIMEOUT", "LLM.RATE_LIMITED", "LLM.UPSTREAM_FAILED"]
    ] = Field(
        default_factory=lambda: [
            "LLM.TIMEOUT",
            "LLM.RATE_LIMITED",
            "LLM.UPSTREAM_FAILED",
        ]
    )
    data_egress_policy: Literal["configured_endpoint", "local_only"] = (
        "configured_endpoint"
    )


class AgentReleaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    model_profile_id: uuid.UUID
    fallback_model_profile_id: uuid.UUID | None = None
    behavior_profile_id: uuid.UUID
    policy_profile_id: uuid.UUID
    evaluation_summary: dict[str, Any]


class TaskReleaseMigrationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: uuid.UUID
    reason: str = Field(min_length=8, max_length=500)


def _next_version(session: Session, model: type[Any], name: str) -> int:
    return (
        int(
            session.scalar(select(func.max(model.version)).where(model.name == name))
            or 0
        )
        + 1
    )


def _behavior_response(item: LLMBehaviorProfile) -> dict[str, object]:
    return {
        "id": str(item.id),
        "name": item.name,
        "version": item.version,
        "configuration": item.configuration,
        "created_by": item.created_by,
        "created_at": item.created_at,
    }


def _policy_response(item: LLMPolicyProfile) -> dict[str, object]:
    return {
        "id": str(item.id),
        "name": item.name,
        "version": item.version,
        "configuration": item.configuration,
        "created_by": item.created_by,
        "created_at": item.created_at,
    }


def _release_response(item: AgentRelease) -> dict[str, object]:
    model = item.model_profile_snapshot
    fallback = item.fallback_model_profile_snapshot
    return {
        "id": str(item.id),
        "name": item.name,
        "version": item.version,
        "status": item.status,
        "is_default": item.is_default,
        "model": model.get("model"),
        "provider_type": model.get("provider_type"),
        "fallback_model": fallback.get("model") if fallback else None,
        "behavior_profile": {
            "name": item.behavior_profile_snapshot.get("name"),
            "version": item.behavior_profile_snapshot.get("version"),
        },
        "policy_profile": {
            "name": item.policy_profile_snapshot.get("name"),
            "version": item.policy_profile_snapshot.get("version"),
        },
        "protocol_version": item.protocol_version,
        "evaluation_summary": item.evaluation_summary,
        "created_by": item.created_by,
        "activated_by": item.activated_by,
        "activated_at": item.activated_at,
        "created_at": item.created_at,
    }


@router.get("/behaviors")
def list_behavior_profiles(_principal: Admin, session: Db) -> list[dict[str, object]]:
    return [
        _behavior_response(item)
        for item in session.scalars(
            select(LLMBehaviorProfile).order_by(
                LLMBehaviorProfile.name, LLMBehaviorProfile.version.desc()
            )
        )
    ]


@router.post("/behaviors", status_code=201)
def create_behavior_profile(
    command: BehaviorProfileInput, principal: Admin, session: Db
) -> dict[str, object]:
    prompts = {
        "intent": INTENT_SYSTEM_PROMPT,
        "rental_intake": RENTAL_SYSTEM_PROMPT,
        "owner_intake": OWNER_SYSTEM_PROMPT,
        **command.prompts,
    }
    guidance = command.additional_instructions.strip()
    if guidance:
        prompts = {role: f"{prompt}\n\n管理员发布的附加行为规范：\n{guidance}" for role, prompt in prompts.items()}
    item = LLMBehaviorProfile(
        name=command.name,
        version=_next_version(session, LLMBehaviorProfile, command.name),
        configuration={
            "prompts": prompts,
            "language": command.language,
            "tone": command.tone,
            "knowledge_version": command.knowledge_version,
            "additional_instructions": guidance,
        },
        created_by=principal.subject,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return _behavior_response(item)


@router.get("/policies")
def list_policy_profiles(_principal: Admin, session: Db) -> list[dict[str, object]]:
    return [
        _policy_response(item)
        for item in session.scalars(
            select(LLMPolicyProfile).order_by(
                LLMPolicyProfile.name, LLMPolicyProfile.version.desc()
            )
        )
    ]


@router.post("/policies", status_code=201)
def create_policy_profile(
    command: PolicyProfileInput, principal: Admin, session: Db
) -> dict[str, object]:
    item = LLMPolicyProfile(
        name=command.name,
        version=_next_version(session, LLMPolicyProfile, command.name),
        configuration=command.model_dump(exclude={"name"}),
        created_by=principal.subject,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return _policy_response(item)


def _model_snapshot(profile: LLMProviderConfig) -> dict[str, object]:
    return {
        "profile_id": str(profile.id),
        "name": profile.name,
        "provider_type": profile.provider_type,
        "base_url": profile.base_url,
        "model": profile.model,
        "api_key_env": profile.api_key_env,
        "capabilities": dict(profile.capabilities or {}),
        "data_egress_policy": profile.data_egress_policy,
    }


@router.get("/releases")
def list_agent_releases(_principal: Admin, session: Db) -> list[dict[str, object]]:
    return [
        _release_response(item)
        for item in session.scalars(
            select(AgentRelease).order_by(AgentRelease.created_at.desc())
        )
    ]


@router.get("/release-audit")
def list_agent_release_audit(
    _principal: Admin, session: Db
) -> list[dict[str, object]]:
    items = session.scalars(
        select(AgentReleaseAudit)
        .order_by(AgentReleaseAudit.created_at.desc())
        .limit(100)
    )
    return [
        {
            "id": str(item.id),
            "release_id": str(item.release_id),
            "action": item.action,
            "actor": item.actor,
            "reason": item.reason,
            "details": item.details,
            "created_at": item.created_at,
        }
        for item in items
    ]


@router.post("/releases", status_code=201)
def create_agent_release(
    command: AgentReleaseInput, principal: Admin, session: Db
) -> dict[str, object]:
    model = session.get(LLMProviderConfig, command.model_profile_id)
    fallback = (
        session.get(LLMProviderConfig, command.fallback_model_profile_id)
        if command.fallback_model_profile_id
        else None
    )
    behavior = session.get(LLMBehaviorProfile, command.behavior_profile_id)
    policy = session.get(LLMPolicyProfile, command.policy_profile_id)
    if (
        not model
        or not behavior
        or not policy
        or (command.fallback_model_profile_id and not fallback)
    ):
        raise HTTPException(
            status_code=404, detail={"code": "LLM.RELEASE_COMPONENT_NOT_FOUND"}
        )
    for candidate in (model, fallback):
        if candidate and (
            not candidate.enabled
            or not (candidate.capabilities or {}).get("structured_output", True)
        ):
            raise HTTPException(
                status_code=409, detail={"code": "LLM.RELEASE_MODEL_UNQUALIFIED"}
            )
        if (
            candidate
            and candidate.api_key_env
            and not _key_configured(candidate.api_key_env)
        ):
            raise HTTPException(status_code=409, detail={"code": "LLM.API_KEY_MISSING"})
    if command.evaluation_summary.get("qualified") is not True:
        raise HTTPException(
            status_code=409, detail={"code": "LLM.RELEASE_EVALUATION_REQUIRED"}
        )
    if fallback and fallback.data_egress_policy != model.data_egress_policy:
        raise HTTPException(
            status_code=409, detail={"code": "LLM.FALLBACK_EGRESS_MISMATCH"}
        )
    policy_egress = str((policy.configuration or {}).get("data_egress_policy") or "")
    if policy_egress and policy_egress != model.data_egress_policy:
        raise HTTPException(
            status_code=409, detail={"code": "LLM.RELEASE_EGRESS_MISMATCH"}
        )
    item = AgentRelease(
        name=command.name,
        version=_next_version(session, AgentRelease, command.name),
        status="published",
        is_default=False,
        model_profile_snapshot=_model_snapshot(model),
        fallback_model_profile_snapshot=_model_snapshot(fallback) if fallback else None,
        behavior_profile_snapshot={
            "name": behavior.name,
            "version": behavior.version,
            **dict(behavior.configuration),
        },
        policy_profile_snapshot={
            "name": policy.name,
            "version": policy.version,
            **dict(policy.configuration),
        },
        evaluation_summary=command.evaluation_summary,
        created_by=principal.subject,
    )
    session.add(item)
    session.flush()
    session.add(
        AgentReleaseAudit(
            release_id=item.id,
            action="published",
            actor=principal.subject,
            reason="qualified release published",
            details={"evaluation_summary": command.evaluation_summary},
        )
    )
    session.commit()
    session.refresh(item)
    return _release_response(item)


@router.post("/releases/{release_id}/activate")
def activate_agent_release(
    release_id: uuid.UUID, principal: Admin, session: Db
) -> dict[str, object]:
    item = session.get(AgentRelease, release_id)
    if not item or item.status != "published":
        raise HTTPException(status_code=404, detail={"code": "LLM.RELEASE_NOT_FOUND"})
    for snapshot in (
        item.model_profile_snapshot,
        item.fallback_model_profile_snapshot,
    ):
        key_env = str((snapshot or {}).get("api_key_env") or "").strip()
        if key_env and not _key_configured(key_env):
            raise HTTPException(status_code=409, detail={"code": "LLM.API_KEY_MISSING"})
    session.execute(update(AgentRelease).values(is_default=False))
    item.is_default = True
    item.activated_by = principal.subject
    item.activated_at = datetime.now(UTC)
    session.add(
        AgentReleaseAudit(
            release_id=item.id,
            action="activated",
            actor=principal.subject,
            reason="selected as default for new tasks",
            details={},
        )
    )
    session.commit()
    session.refresh(item)
    return _release_response(item)


@router.post("/releases/{release_id}/assign-task")
def assign_task_release(
    release_id: uuid.UUID,
    command: TaskReleaseMigrationInput,
    principal: Admin,
    session: Db,
) -> dict[str, object]:
    item = session.get(AgentRelease, release_id)
    task = session.get(UserTask, command.task_id)
    if not item or item.status != "published":
        raise HTTPException(status_code=404, detail={"code": "LLM.RELEASE_NOT_FOUND"})
    if not task:
        raise HTTPException(status_code=404, detail={"code": "USER_TASK.NOT_FOUND"})
    before = str(task.agent_release_id) if task.agent_release_id else None
    task.agent_release_id = item.id
    task.agent_release_assigned_at = datetime.now(UTC)
    session.add(
        AgentReleaseAudit(
            release_id=item.id,
            action="task_migrated",
            actor=principal.subject,
            reason=command.reason,
            details={"task_id": str(task.id), "previous_release_id": before},
        )
    )
    session.commit()
    return {
        "task_id": str(task.id),
        "release_id": str(item.id),
        "effective_next_turn": True,
    }
