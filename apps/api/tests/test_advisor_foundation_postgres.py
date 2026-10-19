from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_owner_listing_postgres import case as owner_case_fixture
from test_owner_listing_postgres import engine as owner_engine_fixture
from test_owner_listing_postgres import publish, request_for

from api.domain.preferences import PreferenceField as F
from api.domain.preferences import (
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    apply_preference_patch,
)
from api.persistence.models import UserTask
from api.services.candidate_evaluation import evaluate_task_candidates
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
)

engine = owner_engine_fixture
owned_case = owner_case_fixture


def test_owned_current_comparison_reads_real_projection_without_mutations(owned_case):
    case = owned_case
    listing = publish(
        case,
        request_for(
            case, rental_mode="shared", landlord_resident=False, private_bathroom=True
        ),
    )
    task_id = uuid4()
    now = datetime.now(UTC)
    state = apply_preference_patch(
        PreferenceState(),
        PreferencePatch(
            base_revision=0,
            operations=(
                PreferenceOperation(
                    op="set",
                    field=F.LANDLORD_RESIDENT_ACCEPTED,
                    value=False,
                    strength="hard",
                    source_message_id="t1",
                    evidence_text="没有屋主",
                ),
                PreferenceOperation(
                    op="set",
                    field=F.PRIVATE_BATHROOM_REQUIRED,
                    value=False,
                    strength="soft",
                    source_message_id="t1",
                    evidence_text="可没有独立卫生间",
                ),
            ),
        ),
        client_message_id="t1",
        user_message="没有屋主，可没有独立卫生间",
        proposed_profile=None,
        accepted_at=now,
    ).state
    with Session(case.engine) as session, session.begin():
        session.add(
            UserTask(
                id=task_id,
                user_id=case.owner,
                task_type="find_home",
                status="active",
                title="Foundation",
                state={},
                revision=1,
                preference_state=state.model_dump(mode="json"),
                preference_revision=state.revision,
                last_activity_at=now,
                conversation_turn_sequence=1,
            )
        )
    with Session(case.engine) as session:
        result = evaluate_task_candidates(
            session,
            owner=case.owner,
            task_id=task_id,
            expected_revision=1,
            listing_ids=(listing.listing_id,),
        )
        assert result[0].group == "verified"
        assert result[0].criteria[0].result == "pass"
        assert result[0].criteria[1].result == "not_applicable"
        assert result[0].criteria[0].fact_revision
        assert session.get(UserTask, task_id).preference_state == state.model_dump(
            mode="json"
        )
        assert not session.dirty
        with pytest.raises(RentalPreferenceNotFoundError):
            evaluate_task_candidates(
                session,
                owner="other-owner",
                task_id=task_id,
                expected_revision=1,
                listing_ids=(listing.listing_id,),
            )
        with pytest.raises(RentalPreferenceRevisionConflictError):
            evaluate_task_candidates(
                session,
                owner=case.owner,
                task_id=task_id,
                expected_revision=0,
                listing_ids=(listing.listing_id,),
            )


def test_new_fact_commit_is_atomic_owned_and_replay_preserves_evidence(owned_case):
    from api.services.rental_preferences import RentalPreferenceService

    case = owned_case
    task_id = uuid4()
    now = datetime.now(UTC)
    with Session(case.engine) as session, session.begin():
        session.add(
            UserTask(
                id=task_id,
                user_id=case.owner,
                task_type="find_home",
                status="active",
                title="Atomic facts",
                state={},
                revision=1,
                preference_state=PreferenceState().model_dump(mode="json"),
                preference_revision=0,
                last_activity_at=now,
                conversation_turn_sequence=0,
            )
        )
    message = "不与屋主同住，可没有独立卫生间"
    patch = PreferencePatch(
        base_revision=0,
        operations=(
            PreferenceOperation(
                op="set",
                field=F.LANDLORD_RESIDENT_ACCEPTED,
                value=False,
                strength="hard",
                source_message_id="t1",
                evidence_text="不与屋主同住",
            ),
            PreferenceOperation(
                op="set",
                field=F.PRIVATE_BATHROOM_REQUIRED,
                value=False,
                strength="soft",
                source_message_id="t1",
                evidence_text="可没有独立卫生间",
            ),
        ),
    )
    with Session(case.engine) as session, session.begin():
        service = RentalPreferenceService(session)
        prepared = service.prepare(
            user_id=case.owner,
            task_id=task_id,
            client_message_id="t1",
            base_revision=0,
            message=message,
        )
        response = service.commit(
            user_id=case.owner,
            task_id=task_id,
            client_message_id="t1",
            base_revision=0,
            message=message,
            digest=prepared.request_hash,
            patch=patch,
            proposed_profile=None,
            proposed_ready=False,
            assistant_reply="已记录",
            model="fixture",
            release_id=None,
            fallback_used=False,
        )
    with Session(case.engine) as session:
        service = RentalPreferenceService(session)
        replay = service.prepare(
            user_id=case.owner,
            task_id=task_id,
            client_message_id="t1",
            base_revision=0,
            message=message,
        )
        assert replay.replay_response == response
        stored = session.get(UserTask, task_id).preference_state
        assert stored["revision"] == 1 and len(stored["values"]) == 2
        assert all(v["updated_at"] and v["evidence_span"] for v in stored["values"])
        assert all(v["task_revision"] == 1 for v in stored["values"])
        with pytest.raises(RentalPreferenceNotFoundError):
            service.prepare(
                user_id="foreign",
                task_id=task_id,
                client_message_id="t1",
                base_revision=0,
                message=message,
            )
