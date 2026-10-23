"""Operator-selected model-family admission, independent of credential scope."""
from api.config import settings
from api.llm.contracts import LLMErrorCode, LLMRuntimeError


def model_allowed(model: str) -> bool:
    return settings.LLM_MODEL_POLICY != "gpt_only" or model.strip().lower().startswith("gpt-")


def require_allowed_models(release) -> None:
    for endpoint in (release.primary, getattr(release, "fallback", None)):
        if endpoint is not None and not model_allowed(endpoint.model):
            raise LLMRuntimeError(LLMErrorCode.CAPABILITY_UNSUPPORTED)
