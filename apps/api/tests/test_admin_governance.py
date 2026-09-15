from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.domain.governance import EvaluationMetrics, evaluate_metrics
from api.routes.admin_llm import LLMProfileInput
from api.security.auth import (
    AuthenticatedPrincipal,
    authorize_admin_audit,
    authorize_admin_data,
    authorize_admin_model,
    authorize_admin_release,
)
from api.services.governance import safe_audit_details


def passing_metrics(**overrides: object) -> EvaluationMetrics:
    values = {
        "scenario_count": 10,
        "requirement_retention_rate": 0.98,
        "structured_success_rate": 0.98,
        "tool_success_rate": 0.95,
        "hard_violation_rate": 0,
        "unsupported_claim_rate": 0,
        "p95_latency_ms": 15_000,
        "estimated_cost_microusd": 100,
        "evaluation_budget_microusd": 100,
    }
    values.update(overrides)
    return EvaluationMetrics.model_validate(values)


def test_release_gate_is_server_computed_and_cost_failure_is_recordable() -> None:
    assert evaluate_metrics(passing_metrics()).passed is True
    result = evaluate_metrics(
        passing_metrics(
            scenario_count=20,
            unsupported_claim_rate=0.01,
            estimated_cost_microusd=101,
        )
    )
    assert result.passed is False
    assert result.failures == (
        "unsupported_claim",
        "evaluation_cost_above_budget",
    )


def test_model_pricing_requires_a_complete_non_negative_pair() -> None:
    valid = LLMProfileInput(
        name="Local",
        provider_type="local",
        base_url="http://127.0.0.1:11434/v1",
        model="qwen",
        pricing={
            "input_microusd_per_million_tokens": 1,
            "output_microusd_per_million_tokens": 2,
        },
    )
    assert valid.pricing["output_microusd_per_million_tokens"] == 2
    with pytest.raises(ValidationError):
        LLMProfileInput(
            name="Incomplete",
            provider_type="local",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen",
            pricing={"input_microusd_per_million_tokens": 1},
        )
    with pytest.raises(ValidationError):
        LLMProfileInput(
            name="Negative",
            provider_type="local",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen",
            pricing={
                "input_microusd_per_million_tokens": -1,
                "output_microusd_per_million_tokens": 2,
            },
        )


@pytest.mark.parametrize(
    ("permission", "authorizer"),
    [
        ("admin:data", authorize_admin_data),
        ("admin:model", authorize_admin_model),
        ("admin:release", authorize_admin_release),
        ("admin:audit", authorize_admin_audit),
    ],
)
def test_admin_capabilities_are_independently_authorized(permission, authorizer) -> None:
    principal = AuthenticatedPrincipal("admin", {"permissions": [permission]})
    assert authorizer(principal) is principal
    with pytest.raises(HTTPException) as error:
        authorizer(AuthenticatedPrincipal("admin", {"permissions": []}))
    assert error.value.status_code == 403


def test_audit_scrubbing_is_recursive() -> None:
    assert safe_audit_details(
        {
            "safe": "yes",
            "nested": {
                "token": "secret",
                "children": [{"prompt": "private", "status": "ok"}],
            },
            "created_at": datetime(2026, 9, 15, tzinfo=UTC),
        }
    ) == {
        "safe": "yes",
        "nested": {"children": [{"status": "ok"}]},
        "created_at": "2026-09-15T00:00:00+00:00",
    }
