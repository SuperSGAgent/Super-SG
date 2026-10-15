from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from api.domain.preferences import (
    PreferenceClarification,
    PreferenceField,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    PreferenceValue,
    RentalProfile,
    apply_preference_patch,
)
from api.persistence.models import RentalPreferenceTurn, UserTask
from api.services.rental_preferences import (
    RentalMessageIdConflictError,
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
    RentalPreferenceService,
    consultation_decision,
    migrate_legacy_state,
    request_hash,
)


def _value(
    field: PreferenceField, value: object, message_id: str = "msg-1"
) -> PreferenceValue:
    return PreferenceValue(
        field=field,
        value=value,
        strength=PreferenceStrength.HARD,
        source_message_id=message_id,
        evidence_text=str(value),
    )


def _set_patch(
    *, base: int, message_id: str, field: PreferenceField, value: object, evidence: str
) -> PreferencePatch:
    return PreferencePatch(
        base_revision=base,
        operations=(
            PreferenceOperation(
                op="set",
                field=field,
                value=value,
                strength=PreferenceStrength.HARD,
                source_message_id=message_id,
                evidence_text=evidence,
            ),
        ),
    )


def _task(*, user_id: str = "user-a", revision: int = 0) -> UserTask:
    now = datetime.now(UTC)
    return UserTask(
        id=uuid4(),
        user_id=user_id,
        task_type="find_home",
        status="active",
        title="Find a home",
        state={},
        revision=1,
        created_at=now,
        updated_at=now,
        last_activity_at=now,
        preference_state=PreferenceState(revision=revision).model_dump(mode="json"),
        preference_revision=revision,
        conversation_turn_sequence=0,
    )


def test_patch_changes_only_named_field_and_preserves_omitted_values() -> None:
    prior = PreferenceState(
        revision=3,
        values=(
            _value(PreferenceField.LOCATION_AREA, "Toa Payoh"),
            _value(PreferenceField.BUDGET_MAX_MONTHLY_SGD, 1800),
        ),
    )
    patch = _set_patch(
        base=3,
        message_id="msg-4",
        field=PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        value=1500,
        evidence="预算改成 1500",
    )

    result = apply_preference_patch(
        prior,
        patch,
        client_message_id="msg-4",
        user_message="预算改成 1500",
        proposed_profile=None,
    )

    values = {item.field: item.value for item in result.state.values}
    assert values == {
        PreferenceField.BUDGET_MAX_MONTHLY_SGD: 1500.0,
        PreferenceField.LOCATION_AREA: "Toa Payoh",
    }
    assert result.state.revision == 4


def test_noop_turn_still_advances_revision_as_a_concurrency_fence() -> None:
    prior = PreferenceState(
        revision=2, values=(_value(PreferenceField.LOCATION_AREA, "NUS"),)
    )
    result = apply_preference_patch(
        prior,
        PreferencePatch(base_revision=2),
        client_message_id="msg-3",
        user_message="请继续",
        proposed_profile=None,
    )
    assert result.changed is False
    assert result.state.revision == 3
    assert result.state.values == prior.values


def test_remove_requires_current_message_id_exact_quote_and_explicit_marker() -> None:
    prior = PreferenceState(
        revision=1, values=(_value(PreferenceField.TRANSIT_MRT, "near MRT"),)
    )
    valid = PreferencePatch(
        base_revision=1,
        operations=(
            PreferenceOperation(
                op="remove",
                field=PreferenceField.TRANSIT_MRT,
                source_message_id="msg-2",
                evidence_text="不需要靠近地铁",
            ),
        ),
    )
    result = apply_preference_patch(
        prior,
        valid,
        client_message_id="msg-2",
        user_message="现在不需要靠近地铁",
        proposed_profile=None,
    )
    assert result.state.values == ()

    invalid = valid.model_copy(
        update={
            "operations": (
                valid.operations[0].model_copy(update={"evidence_text": "靠近地铁"}),
            )
        }
    )
    with pytest.raises(ValueError, match="explicit cancellation"):
        apply_preference_patch(
            prior,
            invalid,
            client_message_id="msg-2",
            user_message="靠近地铁",
            proposed_profile=None,
        )


def test_clarification_is_grounded_and_advances_revision_without_confirming_value() -> (
    None
):
    patch = PreferencePatch(
        base_revision=0,
        clarifications=(
            PreferenceClarification(
                field=PreferenceField.RENTAL_MODE,
                reason="Shared room or shared home is ambiguous.",
                source_message_id="msg-1",
                evidence_text="合租",
            ),
        ),
    )
    result = apply_preference_patch(
        PreferenceState(),
        patch,
        client_message_id="msg-1",
        user_message="我想合租",
        proposed_profile=None,
    )
    assert result.state.values == ()
    assert result.state.pending_clarifications[0].field == PreferenceField.RENTAL_MODE
    assert result.state.revision == 1


def test_profile_change_requires_literal_current_message_evidence() -> None:
    with pytest.raises(ValueError, match="profile evidence"):
        apply_preference_patch(
            PreferenceState(),
            PreferencePatch(base_revision=0),
            client_message_id="msg-1",
            user_message="我想住在 NUS 附近",
            proposed_profile=RentalProfile.STUDENT,
        )


def test_invalid_text_value_is_a_bounded_schema_error() -> None:
    with pytest.raises(ValidationError):
        PreferenceOperation(
            op="set",
            field=PreferenceField.LOCATION_AREA,
            value={"unexpected": "object"},
            strength=PreferenceStrength.HARD,
            source_message_id="msg-1",
            evidence_text="NUS",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (PreferenceField.RENTAL_MODE, ["shared"]),
        (PreferenceField.PRIORITY, ["price"]),
        (PreferenceField.PROPERTY_TYPE, ["unsupported-type"]),
    ],
)
def test_enum_preferences_reject_non_string_model_values_as_validation_errors(
    field: PreferenceField, value: object
) -> None:
    with pytest.raises(ValidationError):
        PreferenceOperation(
            op="set",
            field=field,
            value=value,
            strength=PreferenceStrength.SOFT,
            source_message_id="msg-malformed",
            evidence_text="explicit evidence",
        )


def test_legacy_snapshot_migrates_without_inventing_missing_fields() -> None:
    state = migrate_legacy_state(
        {
            "constraints": [
                {
                    "kind": "budget",
                    "value": "S$1800",
                    "numericValue": 1800,
                    "strength": "hard",
                },
                {"kind": "area", "value": "NUS", "strength": "soft"},
                {"kind": "unsupported", "value": "ignore me", "strength": "hard"},
            ]
        }
    )
    assert state.migrated_from_legacy is True
    assert {item.field for item in state.values} == {
        PreferenceField.BUDGET_MAX_MONTHLY_SGD,
        PreferenceField.LOCATION_AREA,
    }


def test_prepare_replays_identical_request_without_loading_history() -> None:
    task = _task(revision=1)
    digest = request_hash(
        task_id=task.id,
        client_message_id="msg-2",
        base_revision=1,
        message="预算 1500",
    )
    turn = RentalPreferenceTurn(
        task_id=task.id,
        client_message_id="msg-2",
        request_hash=digest,
        sequence=1,
        base_preference_revision=1,
        resulting_preference_revision=2,
        user_message="预算 1500",
        assistant_reply="收到",
        patch={},
        preference_state=PreferenceState(revision=2).model_dump(mode="json"),
        response_payload={"reply": "收到"},
        model="test-model",
    )
    session = MagicMock(spec=Session)
    session.scalar.side_effect = [task, turn]

    prepared = RentalPreferenceService(session).prepare(
        user_id="user-a",
        task_id=task.id,
        client_message_id="msg-2",
        base_revision=1,
        message="预算 1500",
    )

    assert prepared.replay_response == {"reply": "收到"}
    session.scalars.assert_not_called()


def test_prepare_rejects_reused_message_id_stale_revision_and_foreign_task() -> None:
    task = _task(revision=2)
    existing = MagicMock(spec=RentalPreferenceTurn)
    existing.request_hash = "different"
    session = MagicMock(spec=Session)
    session.scalar.side_effect = [task, existing]
    with pytest.raises(RentalMessageIdConflictError):
        RentalPreferenceService(session).prepare(
            user_id="user-a",
            task_id=task.id,
            client_message_id="msg-2",
            base_revision=2,
            message="different request",
        )

    stale_session = MagicMock(spec=Session)
    stale_session.scalar.side_effect = [task, None]
    with pytest.raises(RentalPreferenceRevisionConflictError):
        RentalPreferenceService(stale_session).prepare(
            user_id="user-a",
            task_id=task.id,
            client_message_id="msg-3",
            base_revision=1,
            message="new request",
        )

    foreign = MagicMock(spec=Session)
    foreign.scalar.return_value = None
    with pytest.raises(RentalPreferenceNotFoundError):
        RentalPreferenceService(foreign).prepare(
            user_id="user-b",
            task_id=task.id,
            client_message_id="msg-3",
            base_revision=2,
            message="new request",
        )


def test_commit_updates_authoritative_state_and_appends_turn() -> None:
    task = _task(revision=0)
    session = MagicMock(spec=Session)
    session.scalar.side_effect = [task, None]
    patch = _set_patch(
        base=0,
        message_id="msg-1",
        field=PreferenceField.LOCATION_AREA,
        value="NUS",
        evidence="NUS",
    )
    digest = request_hash(
        task_id=task.id,
        client_message_id="msg-1",
        base_revision=0,
        message="我想住在 NUS 附近",
    )

    result = RentalPreferenceService(session).commit(
        user_id="user-a",
        task_id=task.id,
        client_message_id="msg-1",
        base_revision=0,
        message="我想住在 NUS 附近",
        digest=digest,
        patch=patch,
        proposed_profile=None,
        proposed_ready=True,
        assistant_reply="收到",
        model="test-model",
        release_id=None,
        fallback_used=False,
    )

    assert result["preference_revision"] == 1
    assert result["ready"] is False
    assert "整租一套" in result["reply"]
    assert "整租" in result["reply"]
    assert task.preference_revision == 1
    assert task.conversation_turn_sequence == 1
    added = session.add.call_args.args[0]
    assert isinstance(added, RentalPreferenceTurn)
    assert added.client_message_id == "msg-1"
    assert added.request_hash == digest


def test_consultation_gate_requires_budget_and_rental_mode_before_search() -> None:
    state = PreferenceState(
        values=(
            _value(PreferenceField.DESTINATION_SCHOOL, "NUS"),
            _value(PreferenceField.PRIORITY, "price"),
        )
    )

    decision = consultation_decision(
        state, message="你在NUS附近有没有比较便宜的房源。"
    )

    assert decision.ready is False
    assert decision.missing_fields == (
        PreferenceField.RENTAL_MODE,
        PreferenceField.BUDGET_MAX_MONTHLY_SGD,
    )
    assert decision.reply is not None
    assert "整租一套" in decision.reply
    assert "整租" in decision.reply
    assert "最长通勤时间" not in decision.reply


def test_consultation_gate_searches_after_core_details_are_confirmed() -> None:
    state = PreferenceState(
        values=(
            _value(PreferenceField.DESTINATION_SCHOOL, "NUS"),
            _value(PreferenceField.BUDGET_MAX_MONTHLY_SGD, 1200),
            _value(PreferenceField.RENTAL_MODE, "shared"),
            _value(PreferenceField.RENTAL_PRIVACY, "private_room"),
        )
    )

    decision = consultation_decision(
        state, message="预算最多 1200，想合租，通勤 30 分钟以内。"
    )

    assert decision.ready is True
    assert decision.reply is None


def test_consultation_gate_honors_explicit_immediate_result_request() -> None:
    state = PreferenceState(
        values=(_value(PreferenceField.DESTINATION_SCHOOL, "NUS"),)
    )

    decision = consultation_decision(state, message="预算还没想好，先随便推荐看看")

    assert decision.ready is False


def test_consultation_gate_uses_english_for_english_evidence() -> None:
    state = PreferenceState(
        values=(_value(PreferenceField.DESTINATION_SCHOOL, "NUS"),)
    )

    decision = consultation_decision(
        state, message="Do you have anything affordable near NUS?"
    )

    assert decision.ready is False
    assert decision.reply is not None
    assert "whole unit" in decision.reply
    assert "whole unit or a room" in decision.reply
