import json
import logging

import httpx
import pytest
from pydantic import ValidationError
from test_llm_adapter_contract import endpoint

from api.domain.preferences import (
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferencePatchError,
    PreferenceState,
    RentalProfile,
    apply_preference_patch,
)
from api.llm.contracts import LLMRuntimeError
from api.llm.diagnostics import validation_issues
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.services.rental_extraction import (
    RentalPatchModelOutput,
    preference_model_context,
    record_extraction_failure,
)
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_preferences import consultation_decision, project_constraints


def fallback(message, state=None):
    return evidence_only_preference_fallback(
        message=message,
        client_message_id="current",
        state=state or PreferenceState(),
    )


def test_screenshot_replays_with_complete_grounded_state_and_soft_budget():
    state = PreferenceState()
    for index, message in enumerate(
        [
            "一家三口想整租两房",
            "想住大巴窑附近，预算3000左右",
            "想住大巴窑附近，预算3000左右",
        ]
    ):
        result = fallback(message, state)
        state = apply_preference_patch(
            state,
            result.patch,
            client_message_id="current",
            user_message=message,
            proposed_profile=result.profile,
        ).state
        assert state.profile == "family"
        values = {item.field: item for item in state.values}
        assert values[PreferenceField.HOUSEHOLD_OCCUPANTS].value == 3
        assert values[PreferenceField.BEDROOMS_MINIMUM].value == 2
        assert values[PreferenceField.RENTAL_MODE].value == "whole_unit"
        if index:
            assert values[PreferenceField.LOCATION_AREA].value == "大巴窑"
            assert values[PreferenceField.BUDGET_MAX_MONTHLY_SGD].value == 3000
            assert values[PreferenceField.BUDGET_MAX_MONTHLY_SGD].strength == "soft"
            assert consultation_decision(state, message=message).ready
        for item in result.patch.operations:
            assert item.evidence_text in message
    assert state.revision == 3


@pytest.mark.parametrize(
    ("message", "field", "value", "strength"),
    [
        ("想住 Toa Payoh 附近", "location.area", "Toa Payoh", "hard"),
        ("区域改成宏茂桥", "location.area", "宏茂桥", "hard"),
        ("一家四口", "household.occupants", 4, "hard"),
        ("入住人数3人", "household.occupants", 3, "hard"),
        ("family of three, two bedrooms", "household.occupants", 3, "hard"),
        ("family of three, two bedrooms", "bedrooms.minimum", 2, "hard"),
        ("至少两间卧室", "bedrooms.minimum", 2, "hard"),
        ("预算3000左右", "budget.max_monthly_sgd", 3000, "soft"),
        ("budget around 3000", "budget.max_monthly_sgd", 3000, "soft"),
        ("预算3000", "budget.max_monthly_sgd", 3000, "soft"),
        ("最多3500", "budget.max_monthly_sgd", 3500, "hard"),
        ("不能超过3500", "budget.max_monthly_sgd", 3500, "hard"),
    ],
)
def test_literal_fields_preserve_types_and_strength(message, field, value, strength):
    result = fallback(message)
    values = {item.field: item for item in result.patch.operations}
    assert values[field].value == value
    assert values[field].strength == strength
    assert values[field].evidence_text in message


@pytest.mark.parametrize(
    ("message", "field"),
    [
        ("不要大巴窑", "location.area"),
        ("大巴窑或宏茂桥", "location.area"),
        ("不是三人入住", "household.occupants"),
        ("2到3人", "household.occupants"),
        ("两房或三房", "bedrooms.minimum"),
        ("不要两房", "bedrooms.minimum"),
        ("四房HDB", "bedrooms.minimum"),
        ("NUS或NTU", "destination.school"),
        ("预算3000-4000", "budget.max_monthly_sgd"),
        ("补充信息" * 140 + "预算3000左右", "budget.max_monthly_sgd"),
        ("预算至少3000", "budget.max_monthly_sgd"),
        ("预算3000或者3500", "budget.max_monthly_sgd"),
        ("不要整租", "rental_mode"),
        ("不想住NUS", "destination.school"),
    ],
)
def test_ambiguous_or_negative_literals_do_not_become_confirmed_values(message, field):
    result = fallback(message)
    assert field not in {item.field for item in result.patch.operations}
    assert field in {item.field for item in result.patch.clarifications}
    apply_preference_patch(
        PreferenceState(),
        result.patch,
        client_message_id="current",
        user_message=message,
        proposed_profile=result.profile,
    )


@pytest.mark.parametrize(
    "message", ["三房式HDB", "113人", "预算1234567", "unknown area"]
)
def test_unsupported_literals_are_not_truncated_into_invented_values(message):
    operations = fallback(message).patch.operations
    if message == "三房式HDB":
        assert [(item.field.value, item.value) for item in operations] == [
            ("property.type", "hdb_block")
        ]
    else:
        assert not operations


def test_model_context_has_complete_field_dependent_value_contract():
    context = preference_model_context(PreferenceState(revision=7), "current-id")
    schema = json.loads(context.split("必须满足的完整 JSON Schema：", 1)[1])
    branches = schema["$defs"]["PreferenceOperation"]["oneOf"]
    sets = {item["properties"]["field"]["const"]: item for item in branches[:-1]}
    assert set(sets) == {field.value for field in PreferenceField}
    assert sets["bedrooms.minimum"]["properties"]["value"]["type"] == "integer"
    assert sets["rental_mode"]["properties"]["value"]["enum"] == [
        "whole_unit",
        "shared",
        "any",
    ]
    assert sets["budget.max_monthly_sgd"]["properties"]["value"]["maximum"] == 100_000
    assert sets["location.area"]["properties"]["value"]["type"] == "string"
    assert "current-id" in context and "revision：7" in context
    assert "左右/约/around" in context and "profile=null" in context


@pytest.mark.parametrize("value", ["3000", True, float("nan"), float("inf"), -1])
def test_invalid_numeric_types_still_fail_closed(value):
    with pytest.raises(ValidationError):
        PreferenceOperation(
            op="set",
            field="budget.max_monthly_sgd",
            value=value,
            strength="soft",
            evidence_text="预算",
            source_message_id="current",
        )


def test_schema_diagnostics_redact_inputs_extra_names_and_exception_text(caplog):
    secret = "sensitive-provider-output-SECRET"
    raw = {
        "reply": secret,
        "profile": None,
        "patch": {
            "base_revision": 0,
            "operations": [
                {
                    "op": "set",
                    "field": "budget.max_monthly_sgd",
                    "value": {secret: secret},
                    "strength": "hard",
                    "source_message_id": secret,
                    "evidence_text": secret,
                }
            ],
            "clarifications": [],
        },
        secret: secret,
    }
    with pytest.raises(ValidationError) as caught:
        RentalPatchModelOutput.model_validate(raw)
    issues = validation_issues(caught.value, RentalPatchModelOutput)
    with caplog.at_level(logging.WARNING):
        record_extraction_failure("LLM.MALFORMED_RESPONSE", issues)
    encoded = json.dumps(issues)
    assert "patch.operations.0" in encoded
    assert "budget_not_numeric" in encoded and "extra_field" in encoded
    assert "budget.max_monthly_sgd" in encoded
    assert secret not in encoded + caplog.text
    assert "[unknown]" in encoded


@pytest.mark.parametrize(
    ("change", "path", "reason"),
    [
        ({"base_revision": 4}, "patch.base_revision", "stale_revision"),
        (
            {"source_message_id": "old"},
            "patch.operations.0.source_message_id",
            "wrong_message_id",
        ),
        (
            {"evidence_text": "secret unrelated text"},
            "patch.operations.0.evidence_text",
            "ungrounded_evidence",
        ),
        ({"profile": "family"}, "profile", "ungrounded_profile"),
    ],
)
def test_patch_rejection_has_specific_static_reason(change, path, reason):
    op = {
        "op": "set",
        "field": "location.area",
        "value": "大巴窑",
        "strength": "hard",
        "source_message_id": change.get("source_message_id", "current"),
        "evidence_text": change.get("evidence_text", "大巴窑"),
    }
    patch = PreferencePatch(
        base_revision=change.get("base_revision", 0), operations=[op]
    )
    with pytest.raises(PreferencePatchError) as caught:
        apply_preference_patch(
            PreferenceState(),
            patch,
            client_message_id="current",
            user_message="大巴窑",
            proposed_profile=RentalProfile(change["profile"])
            if "profile" in change
            else None,
        )
    assert caught.value.issue == {"path": path, "reason": reason}


def test_truncated_response_is_classified_without_logging_content(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kwargs: httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "length", "message": {"content": '{"secret":'}}
                ],
            },
            request=httpx.Request("POST", url),
        ),
    )
    with pytest.raises(LLMRuntimeError) as caught:
        OpenAICompatibleAdapter().generate_structured(
            endpoint("openai"),
            messages=[],
            response_model=RentalPatchModelOutput,
            schema_name="rental_preference_patch",
            temperature=0,
            max_output_tokens=800,
            timeout_seconds=1,
        )
    assert caught.value.validation_issues == (
        {"path": "$", "reason": "output_truncated"},
    )


@pytest.mark.parametrize("choice", [None, [], "invalid-choice", 42])
def test_malformed_choice_envelope_is_bounded(monkeypatch, choice):
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kwargs: httpx.Response(
            200, json={"choices": [choice]}, request=httpx.Request("POST", url)
        ),
    )
    with pytest.raises(LLMRuntimeError) as caught:
        OpenAICompatibleAdapter().generate_structured(
            endpoint("openai"),
            messages=[],
            response_model=RentalPatchModelOutput,
            schema_name="rental_preference_patch",
            temperature=0,
            max_output_tokens=800,
            timeout_seconds=1,
        )
    assert caught.value.validation_issues == (
        {"path": "$", "reason": "invalid_response_envelope"},
    )


@pytest.mark.parametrize(
    ("message", "label", "flexible"),
    [
        ("预算3000左右", "预算参考", True),
        ("最多3000", "最高月租", False),
    ],
)
def test_budget_projection_discloses_flexibility_without_changing_numeric_value(
    message, label, flexible
):
    output = fallback(message)
    state = apply_preference_patch(
        PreferenceState(),
        output.patch,
        client_message_id="current",
        user_message=message,
        proposed_profile=None,
    ).state
    item = project_constraints(state)[0]
    assert item["label"] == label
    assert item["numericValue"] == 3000
    assert ("可浮动" in item["value"]) is flexible


@pytest.mark.parametrize("field", ["budget.max_monthly_sgd", "commute.max_minutes"])
def test_large_integer_bounds_do_not_escape_validation(field):
    with pytest.raises(ValidationError):
        PreferenceOperation(
            op="set",
            field=field,
            value=10**400,
            strength="hard",
            evidence_text="explicit number",
            source_message_id="current",
        )
