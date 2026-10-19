import pytest
from pydantic import ValidationError

from api.domain.preferences import (
    PreferencePatchError,
    PreferenceState,
    apply_preference_patch,
)
from api.llm.releases import environment_release
from api.services.rental_extraction import preference_model_context
from api.services.rental_wire import CompactRentalOutput


def output(ops, revision=0):
    return CompactRentalOutput.model_validate(
        {"base_revision": revision, "operations": ops}
    )


def test_compact_transport_injects_only_current_message_identity_and_retains_evidence_validation():
    message = "最多1500，没有屋主，可没有独立卫生间"
    wire = output(
        [
            {"f": "budget.max_monthly_sgd", "v": 1500, "s": "hard", "q": "最多1500"},
            {
                "f": "landlord_resident.accepted",
                "v": False,
                "s": "hard",
                "q": "没有屋主",
            },
            {
                "f": "private_bathroom.required",
                "v": False,
                "s": "soft",
                "q": "可没有独立卫生间",
            },
        ]
    )
    canonical = wire.canonical("current")
    assert {op.source_message_id for op in canonical.patch.operations} == {"current"}
    actual = apply_preference_patch(
        PreferenceState(),
        canonical.patch,
        user_message=message,
        client_message_id="current",
        proposed_profile=None,
    ).state
    values = {v.field.value: v.value for v in actual.values}
    assert values == {
        "budget.max_monthly_sgd": 1500,
        "landlord_resident.accepted": False,
        "private_bathroom.required": False,
    }
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(
            PreferenceState(),
            canonical.patch,
            user_message="其他消息",
            client_message_id="current",
            proposed_profile=None,
        )


def test_compact_transport_cannot_smuggle_identity_or_skip_canonical_types():
    with pytest.raises(ValidationError):
        output(
            [
                {
                    "f": "budget.max_monthly_sgd",
                    "v": 1500,
                    "s": "hard",
                    "q": "最多1500",
                    "source_message_id": "other",
                }
            ]
        )
    malformed = output(
        [{"f": "budget.max_monthly_sgd", "v": -10, "s": "hard", "q": "预算1500"}]
    )
    recovered = malformed.canonical("current")
    assert not recovered.patch.operations
    assert recovered.patch.clarifications[0].field.value == "budget.max_monthly_sgd"
    assert recovered._wire_issues


def test_compact_transport_cannot_bypass_revision_fence_or_removal_evidence():
    stale = output([], revision=2).canonical("m")
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(
            PreferenceState(),
            stale.patch,
            user_message="你好",
            client_message_id="m",
            proposed_profile=None,
        )
    removal = output(
        [{"f": "budget.max_monthly_sgd", "o": "remove", "q": "你好"}]
    ).canonical("m")
    with pytest.raises(PreferencePatchError):
        apply_preference_patch(
            PreferenceState(),
            removal.patch,
            user_message="你好",
            client_message_id="m",
            proposed_profile=None,
        )


def test_compact_protocol_keeps_existing_call_and_output_budgets_and_legacy_schema():
    release = environment_release()
    assert release.policy["max_output_tokens"] == 800
    assert release.policy["max_calls_per_turn"] == 1
    compact = preference_model_context(PreferenceState(), "m", compact=True)
    legacy = preference_model_context(PreferenceState(), "m")
    assert "CompactRentalOutput" in compact
    assert "RentalPatchModelOutput" in legacy
    assert release.prompt("preference_patch_compact") != release.prompt(
        "preference_patch"
    )


def test_invalid_compact_field_preserves_independent_valid_model_facts_and_records_degradation():
    from api.services.rental_extraction import recover_model_preferences

    wire = output(
        [
            {"f": "budget.max_monthly_sgd", "v": -10, "s": "hard", "q": "预算1500"},
            {
                "f": "landlord_resident.accepted",
                "v": False,
                "s": "hard",
                "q": "没有屋主",
            },
        ]
    )
    model = wire.canonical("m")
    assert [op.field.value for op in model.patch.operations] == [
        "landlord_resident.accepted"
    ]
    repaired, issues = recover_model_preferences(
        model,
        state=PreferenceState(),
        message="预算1500，没有屋主",
        client_message_id="m",
    )
    assert issues
    assert any(
        op.field.value == "landlord_resident.accepted"
        for op in repaired.patch.operations
    )


def test_compact_schema_contains_the_same_field_dependent_enum_and_value_contract():
    schema = CompactRentalOutput.model_json_schema()["$defs"]["CompactValue"]
    variants = schema["oneOf"]
    priority = next(
        v for v in variants if v["properties"].get("f", {}).get("const") == "priority"
    )
    assert priority["properties"]["v"]["enum"] == [
        "price",
        "comfort",
        "commute",
        "flexible",
    ]
