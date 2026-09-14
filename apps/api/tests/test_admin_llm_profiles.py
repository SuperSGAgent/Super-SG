import pytest
from pydantic import ValidationError

from api.routes.admin_llm import LLMProfileInput
from api.services import llm_profiles


def test_remote_profiles_reference_server_environment_keys() -> None:
    profile = LLMProfileInput(
        name="ChatGPT",
        provider_type="openai",
        base_url="https://api.openai.com/v1/",
        model="gpt-5",
        api_key_env="OPENAI_API_KEY",
    )
    assert profile.base_url == "https://api.openai.com/v1"
    with pytest.raises(ValidationError):
        LLMProfileInput(
            name="Unsafe",
            provider_type="grok",
            base_url="https://key@example.test/v1",
            model="grok-4",
            api_key_env="literal-secret",
        )


def test_local_openai_compatible_profile_can_omit_key() -> None:
    profile = LLMProfileInput(
        name="Local",
        provider_type="local",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen-local",
    )
    assert profile.api_key_env is None


def test_profile_endpoint_and_local_egress_are_bounded() -> None:
    with pytest.raises(ValidationError):
        LLMProfileInput(
            name="Unapproved endpoint",
            provider_type="openai_compatible",
            base_url="https://unapproved.example/v1",
            model="model",
        )
    with pytest.raises(ValidationError):
        LLMProfileInput(
            name="Not local",
            provider_type="openai",
            base_url="https://api.openai.com/v1",
            model="gpt-5",
            api_key_env="OPENAI_API_KEY",
            data_egress_policy="local_only",
        )


def test_environment_default_remains_fallback_without_active_profile(monkeypatch) -> None:
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def scalar(self, _statement):
            return None

    monkeypatch.setattr(llm_profiles, "SessionFactory", Session)
    monkeypatch.setattr(llm_profiles.settings, "LLM_PROVIDER", "openai_compatible")
    monkeypatch.setattr(llm_profiles.settings, "LLM_API_BASE_URL", "http://model.test/v1")
    monkeypatch.setattr(llm_profiles.settings, "LLM_MODEL", "fallback-model")
    monkeypatch.setattr(llm_profiles.settings, "LLM_API_KEY_ENV", "OPENAI_API_KEY")
    monkeypatch.setattr(llm_profiles.settings, "OPENAI_API_KEY", "test-key")
    profile = llm_profiles.resolve_active_llm_profile()
    assert profile.model == "fallback-model"
    assert profile.managed is False
