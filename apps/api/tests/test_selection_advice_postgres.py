"""Actual PostgreSQL snapshots and strict JSON rollback, no live model claim."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_advisor_ranking import candidate, inventory, preferences
from test_listing_feedback_postgres import case as feedback_case
from test_listing_feedback_postgres import engine as feedback_engine
from test_listing_feedback_postgres import rejection, snapshot

from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import PreferenceState
from api.domain.recommendations import RecommendationExperience
from api.domain.rental_advisor import AdvisorDecision
from api.persistence.models import RentalWorkflowRun, UserTask
from api.services.listing_feedback import ListingFeedbackService
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import RentalPreferenceNotFoundError
from api.services.rental_search import search_request_for_preferences

case = feedback_case
engine = feedback_engine


def test_verified_first_choice_persists_with_backups_and_legacy_missing_is_unknown(
    case,
):
    with Session(case.engine) as session, session.begin():
        original = snapshot(case, session)
        state = preferences().model_copy(update={"revision": 2})
        task = session.get(UserTask, case.task_id)
        task.preference_state = state.model_dump(mode="json")
        task.preference_revision = state.revision
        best, backup = candidate("SOFT_MATCH", "SOFT_MATCH"), candidate()
        ranked = rank_search_result(state, inventory(best, backup))
        # Store the same source/accepted-state assessment under the actual
        # persisted subject, not the generic ranking fixture's owner/task.
        from api.domain.rental_decision import assess_candidate, assessment_input
        from api.domain.search import SearchScreening
        rows = []
        for row in ranked.listings:
            context = row.candidate_assessment.assessment_context.model_copy(update={
                "owner_id": case.owner, "task_id": str(case.task_id), "catalog_revision": None})
            current = assess_candidate(assessment_input(row), context)
            rows.append(row.model_copy(update={"candidate_assessment": current,
                "screening": SearchScreening(**current.screening_result.model_dump())}))
        ranked = ranked.model_copy(update={"listings": tuple(rows)})
        prior = session.get(RentalWorkflowRun, original.binding.workflow_run_id)
        values = {
            c.name: getattr(prior, c.name)
            for c in RentalWorkflowRun.__table__.columns
            if c.name not in {"id", "created_at", "updated_at"}
        }
        values.update(
            client_message_id="SPEC055-" + uuid4().hex,
            expected_preference_revision=2,
            resulting_preference_revision=2,
        )
        run = RentalWorkflowRun(**values)
        session.add(run)
        session.flush()
        experience = RecommendationService(session).build_and_store(
            user_id=case.owner,
            task_id=case.task_id,
            workflow_run_id=run.id,
            state=state,
            search_request=search_request_for_preferences(state),
            search_result=ranked,
            advisor=AdvisorDecision(
                action="recommend",
                preference_revision=state.revision,
                candidate_ids=tuple(str(r.listing_id) for r in ranked.listings),
                summary="Synthetic verified comparison, no live model",
            ),
        )
        session.flush()
        loaded = RecommendationService(session).current(
            user_id=case.owner, task_id=case.task_id
        )
        assert loaded.binding.snapshot_id == experience.binding.snapshot_id
        assert loaded.selection_advice.first_choice_id == best.listing_id
        assert loaded.selection_advice.alternative_ids == (backup.listing_id,)
        assert loaded.selection_advice.evidence
        assert PreferenceState.model_validate(task.preference_state) == state
        legacy = experience.json_payload()
        del legacy["selection_advice"]
        assert RecommendationExperience.model_validate(legacy).selection_advice is None


def test_persisted_advice_binds_current_snapshot_and_feedback_invalidation(case):
    with Session(case.engine) as session, session.begin():
        experience = snapshot(case, session)
        assert experience.selection_advice.status == "withheld"
        assert experience.selection_advice.reason_code == "NOT_A_RECOMMENDATION"
        loaded = RecommendationService(session).current(
            user_id=case.owner, task_id=case.task_id
        )
        assert loaded.selection_advice == experience.selection_advice
        ListingFeedbackService(session).apply(
            case.owner, case.task_id, rejection(experience)
        )
        with pytest.raises(RentalPreferenceNotFoundError):
            RecommendationService(session).current(
                user_id=case.owner, task_id=case.task_id
            )


def test_default_null_advice_still_blocks_old_strict_json_downgrade(case):
    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    migration = script.get_revision("20261020_0044").module
    with Session(case.engine) as session, session.begin():
        experience = snapshot(case, session)
        session.execute(
            text(
                "UPDATE rental_recommendation_snapshots SET response_payload = CAST(:payload AS jsonb) WHERE id=:id"
            ),
            {
                "payload": json.dumps(
                    experience.json_payload() | {"selection_advice": None}
                ),
                "id": experience.binding.snapshot_id,
            },
        )
        with (
            Operations.context(MigrationContext.configure(session.connection())),
            pytest.raises(RuntimeError, match="strict selection-advice"),
        ):
            migration.downgrade()
