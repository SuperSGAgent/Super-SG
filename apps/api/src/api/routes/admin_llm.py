from __future__ import annotations

import os
import re
import uuid
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.config import settings
from api.persistence.models import LLMProviderConfig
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
