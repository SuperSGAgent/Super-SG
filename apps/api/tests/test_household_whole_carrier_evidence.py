"""Whole-carrier quantity ownership, both canonical and strict writers."""

import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pytest

from api.domain.model_preferences import apply_model_preference_patch
from api.domain.preferences import (
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.domain.rental_need_changes import RentalNeedChanges
from api.domain.renter_actor import bind_renter_actor_context

GOLD = Path(__file__).parent / "fixtures" / "source33_whole_carrier_contract.json"
assert (
    hashlib.sha256(GOLD.read_bytes()).hexdigest()
    == "45b84e8cabdd8a4cf33c5ab8fe911176210e75fc0b9714489d0c9ceba093c293"
)
CASES = json.loads(GOLD.read_text())["cases"]
IDENTITY = {"owner_id": "owner", "task_id": "task", "epoch": 0, "message_id": "current"}
AT = datetime(2026, 11, 1, tzinfo=UTC)


@pytest.mark.parametrize("writer", ["model", "strict"])
@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_full_carrier_owned_people_boundary(case, writer):
    prior = PreferenceState()
    before = prior.model_dump_json()
    raw = case["message"]
    context = (
        bind_renter_actor_context(
            reports=(raw,), current_message=raw, owned_context=IDENTITY
        )
        if case["genuine_context"]
        else None
    )
    context_before = asdict(context) if context is not None else None
    for op in case["operations"]:
        assert raw[slice(*op["selected_span"])] == op["quote"]

    def write():
        patch = PreferencePatch(
            base_revision=0,
            operations=[
                {
                    "op": "set",
                    "field": op["field"],
                    "value": op["value"],
                    "strength": "hard",
                    "source_message_id": "current",
                    "evidence_text": op["quote"],
                }
                for op in case["operations"]
            ],
        )
        kw = {
            "client_message_id": "current",
            "user_message": raw,
            "proposed_profile": None,
            "accepted_at": AT,
            "actor_context": context,
            "owned_context": IDENTITY if context is not None else None,
        }
        if writer == "model":
            return apply_model_preference_patch(prior, patch, **kw).state
        return apply_preference_patch(prior, patch, strict_proposal=True, **kw).state

    if case["admit_both_writers"]:
        state = write()
        actual = {v.field.value: v for v in state.values}
        assert set(actual) == {op["field"] for op in case["operations"]}
        for op in case["operations"]:
            v = actual[op["field"]]
            assert v.value == op["value"] and v.source_message_id == "current"
            assert v.evidence_text and raw[slice(*v.evidence_span)] == v.evidence_text
            assert str(v.strength.value) == "hard"
        assert state.profile == prior.profile
    else:
        with pytest.raises(ValueError):
            write()
    assert prior.model_dump_json() == before
    if context is not None:
        assert asdict(context) == context_before


@pytest.mark.parametrize("writer", ["model", "strict"])
def test_original_dto_without_model_retry_or_selected_clause_override(writer):
    raw = CASES[0]["message"]
    prior = PreferenceState()
    patch = (
        RentalNeedChanges(occupants=1, budget_ceiling_sgd=1550)
        .to_action(raw, prior_state=prior)
        .patch(0, "current", raw)
    )
    assert all(op.evidence_text == raw for op in patch.operations)
    kw = {
        "client_message_id": "current",
        "user_message": raw,
        "proposed_profile": None,
        "accepted_at": AT,
    }
    state = (
        apply_model_preference_patch(prior, patch, **kw)
        if writer == "model"
        else apply_preference_patch(prior, patch, strict_proposal=True, **kw)
    ).state
    assert {v.field.value: v.value for v in state.values} == {
        "household.occupants": 1,
        "budget.max_monthly_sgd": 1550,
    }
    assert state.profile == prior.profile


@pytest.mark.parametrize(
    "message,count,admit",
    [
        ("我们两个人入住。请继续看广告。", 2, True),
        ("我们三个人住。请继续看广告。", 3, True),
        ("目前三个人入住。请继续看广告。", 3, True),
        ("目前我一个人住。请继续看广告。", 1, True),
        ("朋友两个人入住。请继续看广告。", 2, False),
        ("同事三个人入住。请继续看广告。", 3, False),
        ("My friend lives alone. Please continue looking at the listing.", 1, False),
    ],
)
@pytest.mark.parametrize("writer", ["model", "strict"])
def test_current_people_subject_not_temporal_modifier_or_foreign_household(
    message, count, admit, writer
):
    prior = PreferenceState()
    patch = PreferencePatch(
        base_revision=0,
        operations=[
            {
                "field": "household.occupants",
                "op": "set",
                "value": count,
                "strength": "hard",
                "source_message_id": "current",
                "evidence_text": message,
            }
        ],
    )

    def write():
        kw = {
            "client_message_id": "current",
            "user_message": message,
            "proposed_profile": None,
        }
        if writer == "model":
            return apply_model_preference_patch(prior, patch, **kw).state
        return apply_preference_patch(prior, patch, strict_proposal=True, **kw).state

    if admit:
        state = write()
        assert {v.field.value: v.value for v in state.values} == {
            "household.occupants": count
        }
    else:
        with pytest.raises(ValueError):
            write()
