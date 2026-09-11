from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy import select

from api.config import settings
from api.persistence.models import LLMProviderConfig
from api.persistence.session import SessionFactory


@dataclass(frozen=True)
class ResolvedLLMProfile:
    name: str
    provider_type: str
    base_url: str
    model: str
    api_key: str
    api_key_env: str | None
    managed: bool


def _key_from_environment(name: str | None) -> str:
    if not name:
        return ""
    return str(getattr(settings, name, "") or os.getenv(name, ""))


def resolve_active_llm_profile() -> ResolvedLLMProfile:
    with SessionFactory() as session:
        profile = session.scalar(
            select(LLMProviderConfig).where(
                LLMProviderConfig.enabled.is_(True),
                LLMProviderConfig.is_active.is_(True),
            )
        )
    if profile is not None:
        return ResolvedLLMProfile(
            name=profile.name,
            provider_type=profile.provider_type,
            base_url=profile.base_url.rstrip("/"),
            model=profile.model,
            api_key=_key_from_environment(profile.api_key_env),
            api_key_env=profile.api_key_env,
            managed=True,
        )
    fallback_env = settings.LLM_API_KEY_ENV.strip() or None
    return ResolvedLLMProfile(
        name="Environment default",
        provider_type=settings.LLM_PROVIDER,
        base_url=settings.LLM_API_BASE_URL.rstrip("/"),
        model=settings.LLM_MODEL,
        api_key=_key_from_environment(fallback_env),
        api_key_env=fallback_env,
        managed=False,
    )
