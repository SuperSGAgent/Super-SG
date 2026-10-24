from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_advisor_ranking import inventory
from test_advisor_routes_postgres import case, engine  # noqa: F401
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.commute.advisor_evaluation import apply_route_evidence
from api.commute.estimates import (
    CommuteEstimateRequest,
    estimate_scenario,
    reference_departure,
)
from api.domain.preferences import PreferenceState, apply_preference_patch
from api.persistence.models import UserTask
from api.services.commute_estimates import CommuteEstimateService
from api.services.commutes import CommuteConflictError, CommuteNotFoundError
from api.services.rental_fallback import evidence_only_preference_fallback
from api.services.rental_search import search_request_for_preferences


def test_frequent_destination_frequency_and_minutes_are_not_residential_area():
    message = "我每周三次去One-North工作，希望通勤30分钟以内"
    fallback = evidence_only_preference_fallback(
        message=message, client_message_id="frequent-1", state=PreferenceState()
    )
    state = apply_preference_patch(
        PreferenceState(),
        fallback.patch,
        user_message=message,
        client_message_id="frequent-1",
        proposed_profile=None,
    ).state
    values = {v.field.value: v.value for v in state.values}
    assert values["destination.frequent"] == "One-North"
    assert values["commute.frequency"] == "3/week"
    assert next(v.evidence_text for v in state.values if v.field.value == "commute.frequency") == "每周三次"
    assert values["commute.max_minutes"] == 30
    query = search_request_for_preferences(state)
    assert query.locations == () and query.destination_anchors == ("One-North",)
    assert not any(k in values for k in ("commute.mode", "commute.time_window"))
    from api.routes.rental_chat import RentalChatResponse
    from api.services.rental_preferences import project_constraints

    response = RentalChatResponse(
        reply="Recorded",
        model="rules",
        profile="general",
        constraints=project_constraints(state),
        preference_state=state,
    )
    assert {c.kind for c in response.constraints} >= {
        "destination",
        "frequency",
        "commute",
    }


def test_reference_weekday_and_explicit_unsupported_modes():
    now = datetime(2026, 10, 23, 12, tzinfo=UTC)  # Friday in Singapore
    assert reference_departure(now).isoformat() == "2026-10-26T08:30:00+08:00"
    request = CommuteEstimateRequest(
        task_id=uuid4(), preference_revision=1, client_request_id=uuid4()
    )
    state = PreferenceState(revision=1, values=(preference("commute.max_minutes", 30),))
    scenario = estimate_scenario(state, request, uuid4(), now=now)
    assert scenario.mode == "transit" and scenario.estimate_basis == "reference_weekday"
    assert not any(v.field.value == "commute.mode" for v in state.values)
    state = state.model_copy(
        update={"values": state.values + (preference("commute.mode", "drive"),)}
    )
    assert estimate_scenario(state, request, uuid4(), now=now) is None


@pytest.mark.parametrize("strength", ["hard", "soft"])
def test_assumed_scenario_never_certifies_hard_commute_limit(strength):
    state = PreferenceState(
        revision=1, values=(preference("commute.max_minutes", 30, strength),)
    )
    row = _listing(rent=1300, eligibility="needs_confirmation")
    result = apply_route_evidence(
        state,
        inventory(row),
        {
            row.listing_id: SimpleNamespace(
                id=uuid4(), status="available", total_seconds=601
            )
        },
        estimated=True,
    )
    decision = next(
        d
        for d in result.listings[0].screening.decisions
        if d.criterion_id == "preference:commute.max_minutes"
    )
    assert decision.status.value == ("UNKNOWN" if strength == "hard" else "SOFT_MATCH")
    assert "单方案参考" in decision.explanation
    assert decision.evidence.normalized_value == pytest.approx(601 / 60)


def test_estimate_owned_revision_fenced_and_idempotent_without_requiring_form(case):  # noqa: F811
    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        task.preference_state = state.model_copy(
            update={
                "values": state.values
                + (preference("destination.frequent", "Public UAT destination"),)
            }
        ).model_dump(mode="json")
    req = CommuteEstimateRequest(
        task_id=case.task_id, preference_revision=1, client_request_id=uuid4()
    )
    provider = Mock()
    with Session(case.engine) as s, s.begin():
        result = CommuteEstimateService(s).start(
            user_id=case.owner, request=req, address_provider=provider
        )
        assert (
            result.status == "queued"
            and result.batch.query.estimate_basis == "reference_weekday"
        )
        first = result.batch.id
        again = CommuteEstimateService(s).start(
            user_id=case.owner, request=req, address_provider=provider
        )
        assert again.batch.id == first
        provider.resolve.assert_not_called()
    with Session(case.engine) as s:
        with pytest.raises(CommuteNotFoundError):
            CommuteEstimateService(s).start(
                user_id="another-user", request=req, address_provider=provider
            )
        with pytest.raises(CommuteConflictError):
            CommuteEstimateService(s).start(
                user_id=case.owner,
                request=req.model_copy(update={"feedback_revision": 9}),
                address_provider=provider,
            )
    assert not provider.mock_calls


def test_estimate_metadata_is_not_forwarded_to_strict_worker_request(case):  # noqa: F811
    from test_advisor_routes_postgres import FixtureProvider, run

    from api.persistence.models import AdvisorRouteBatch
    from api.services.advisor_routes import AdvisorRouteService

    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        task.preference_state = state.model_copy(
            update={
                "values": state.values
                + (preference("destination.frequent", "Public UAT destination"),)
            }
        ).model_dump(mode="json")
    req = CommuteEstimateRequest(
        task_id=case.task_id, preference_revision=1, client_request_id=uuid4()
    )
    with Session(case.engine) as s, s.begin():
        result = CommuteEstimateService(s).start(
            user_id=case.owner, request=req, address_provider=Mock()
        )
        batch_id = result.batch.id
    provider = FixtureProvider()
    run(case, provider)
    with Session(case.engine) as s:
        batch = s.get(AdvisorRouteBatch, batch_id)
        assert batch.status == "completed" and 1 <= provider.calls <= 10
        response = AdvisorRouteService(s).progress(batch)
        assert response["query"]["estimate_basis"] == "reference_weekday"
        assert response["recommendation"]["high_impact_disclosures"] is not None


def test_downgrade_blocks_new_persisted_preference_fields_even_without_routes(case):  # noqa: F811
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    with Session(case.engine) as s:
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        task.preference_state = state.model_copy(
            update={
                "values": state.values
                + (preference("destination.frequent", "Public UAT destination"),)
            }
        ).model_dump(mode="json")
        s.flush()
        with (
            Operations.context(MigrationContext.configure(s.connection())),
            pytest.raises(RuntimeError, match="persisted conversation"),
        ):
            script.get_revision("20261020_0045").module.downgrade()
        s.rollback()


def test_rich_ambiguous_provider_candidates_require_only_place_confirmation(case):  # noqa: F811
    from sqlalchemy import select

    from api.enrichment.domain import AddressCandidate, AddressResolution
    from api.persistence.models import AdvisorRouteBatch

    with Session(case.engine) as s, s.begin():
        task = s.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        task.preference_state = state.model_copy(
            update={
                "values": state.values
                + (preference("destination.frequent", "Ambiguous campus"),)
            }
        ).model_dump(mode="json")
    provider = Mock()
    provider.resolve.return_value = AddressResolution(
        query_text="Ambiguous campus",
        precision="area",
        ambiguous=True,
        provider_version="common-elastic-v2",
        candidates=[
            AddressCandidate(
                address="Building A",
                latitude=1.31,
                longitude=103.81,
                block="21",
                road="Road",
                building="Building A",
            )
        ],
    )
    req = CommuteEstimateRequest(
        task_id=case.task_id, preference_revision=1, client_request_id=uuid4()
    )
    with Session(case.engine) as s, s.begin():
        result = CommuteEstimateService(s).start(
            user_id=case.owner, request=req, address_provider=provider
        )
        assert result.status == "needs_confirmation"
        assert result.destination.candidates[0].building == "Building A"
        assert not list(
            s.scalars(
                select(AdvisorRouteBatch).where(
                    AdvisorRouteBatch.task_id == case.task_id
                )
            )
        )
        assert not result.batch


@pytest.mark.parametrize("strength,expected", [("hard", "UNKNOWN"), ("soft", "SOFT_MISS")])
def test_estimated_comparison_uses_median_without_promoting_hard_limit(strength, expected):
    state = PreferenceState(revision=1, values=(preference("commute.max_minutes", 30, strength),))
    row = _listing(rent=1300, eligibility="needs_confirmation")
    route = SimpleNamespace(id=uuid4(), status="available", total_seconds=1200,
        evidence={"itineraries": [
            {"total_seconds": n, "walking_seconds": 300, "transfers": 1, "legs": []}
            for n in (1200, 2400, 3600)]})
    result = apply_route_evidence(state, inventory(row), {row.listing_id: route}, estimated=True)
    decision = next(d for d in result.listings[0].screening.decisions if d.criterion_id == "preference:commute.max_minutes")
    assert decision.status.value == expected
    assert decision.evidence.normalized_value == 40
    assert "3个可用方案" in decision.explanation and "中位数" in decision.explanation
    assert route.total_seconds == 1200
