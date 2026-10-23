from dataclasses import replace

import pytest
from pydantic import ValidationError

from api.config import settings
from api.llm.contracts import LLMRuntimeError
from api.llm.model_policy import model_allowed, require_allowed_models
from api.llm.releases import environment_release
from api.llm.runtime import AgentRuntime
from api.routes.admin_llm import LLMProfileInput


@pytest.mark.parametrize("model",["qwen-plus","qwen-vl-max","qwen3-asr-flash","grok-3","local-model"])
def test_only_gpt_policy_rejects_non_gpt_primary_and_fallback_before_execution(monkeypatch,model):
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    baseline=environment_release()
    primary=replace(baseline.primary,model="gpt-6.1-sol")
    allowed=replace(baseline,primary=primary,fallback=None)
    require_allowed_models(allowed)
    rejected=replace(primary,model=model)
    for release in (replace(allowed,primary=rejected),replace(allowed,fallback=rejected)):
        with pytest.raises(LLMRuntimeError):require_allowed_models(release)
        runtime=AgentRuntime(release)
        monkeypatch.setattr(runtime.adapter,"generate_text",lambda *a,**k:pytest.fail("forbidden provider call"))
        with pytest.raises(LLMRuntimeError):runtime.generate_text(role="rental_intake",messages=[])
    assert not model_allowed(model)


def test_model_administration_cannot_reintroduce_qwen_in_gpt_only_mode(monkeypatch):
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    with pytest.raises(ValidationError,match="only GPT"):
        LLMProfileInput(name="retired",provider_type="local",base_url="http://127.0.0.1:11434/v1",model="qwen-plus")
    assert LLMProfileInput(name="GPT",provider_type="openai",base_url="https://api.openai.com/v1",model="gpt-6.1-sol",api_key_env="OPENAI_API_KEY").model=="gpt-6.1-sol"


def test_gpt_only_missing_api_credentials_never_uses_removed_vendor(monkeypatch):
    from api.services import speech
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    monkeypatch.setattr(settings,"SPEECH_MODEL","qwen3-asr-flash")
    monkeypatch.setattr(settings,"SPEECH_API_KEY_ENV","DASHSCOPE_API_KEY")
    monkeypatch.setattr(settings,"DASHSCOPE_API_KEY","fixture-secret")
    monkeypatch.setattr(settings,"SPEECH_API_BASE_URL","https://speech.example/v1")
    monkeypatch.setattr(speech,"urlopen",lambda *a,**k:pytest.fail("removed speech provider invoked"))
    with pytest.raises(speech.SpeechProviderUnavailableError):speech.transcribe_audio(b"audio","audio/webm")


def test_direct_adapter_cannot_bypass_model_admission(monkeypatch):
    from api.llm.openai_compatible import OpenAICompatibleAdapter
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    rejected=replace(environment_release().primary,model="qwen-plus")
    with pytest.raises(LLMRuntimeError):
        OpenAICompatibleAdapter().generate_text(rejected,messages=[],temperature=0,max_output_tokens=20,timeout_seconds=1)


def test_saved_non_gpt_profile_cannot_be_reactivated(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    from fastapi import HTTPException

    from api.routes.admin_llm import activate_profile
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    session=SimpleNamespace(get=lambda *a:SimpleNamespace(model="qwen-plus",capabilities={}))
    with pytest.raises(HTTPException) as error:activate_profile(uuid4(),SimpleNamespace(subject="fixture"),session)
    assert error.value.status_code==409 and error.value.detail["code"]=="LLM.MODEL_POLICY_FORBIDDEN"


def test_historical_extraction_provider_cannot_call_retired_model(monkeypatch):
    from api.providers.extraction import (
        OpenAICompatibleExtractionProvider,
        ProviderConfigurationError,
    )
    monkeypatch.setattr(settings,"LLM_MODEL_POLICY","gpt_only")
    provider=OpenAICompatibleExtractionProvider(model="qwen-plus",base_url="https://example.invalid",api_key="fixture",timeout_seconds=1,max_tokens=50)
    with pytest.raises(ProviderConfigurationError):provider.extract("租金2000")
