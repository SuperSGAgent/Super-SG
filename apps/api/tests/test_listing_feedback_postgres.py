"""Actual owned PostgreSQL and synthetic inventory; no live model/provider proof."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from test_advisor_routes_postgres import FixtureProvider, start
from test_advisor_routes_postgres import case as route_case
from test_advisor_routes_postgres import engine as route_engine
from test_advisor_routes_postgres import request as route_request
from test_advisor_routes_postgres import run as run_routes

from api.domain.advisor_ranking import rank_search_result
from api.domain.listing_feedback import ListingFeedbackRequest
from api.domain.preferences import PreferenceState
from api.domain.rental_advisor import AdvisorDecision
from api.main import app
from api.persistence.models import (
    AdvisorRouteBatch,
    CommuteRouteCache,
    ListingFeedbackEvent,
    RentalRecommendationSnapshot,
    RentalWorkflowRun,
    RenterPreferenceMemory,
    UserTask,
)
from api.routes.user_tasks import user_task_session
from api.security.auth import AuthenticatedPrincipal, verify_access_token
from api.services.advisor_routes import AdvisorRouteService
from api.services.commutes import CommuteConflictError
from api.services.listing_feedback import (
    FeedbackConflictError,
    FeedbackNotFoundError,
    ListingFeedbackService,
)
from api.services.recommendations import RecommendationService
from api.services.rental_preferences import (
    RentalPreferenceNotFoundError,
    RentalPreferenceRevisionConflictError,
)
from api.services.rental_search import search_request_for_preferences
from api.services.search import search_listings
from api.services.user_tasks import UserTaskService


@pytest.fixture(scope="module")
def engine():
    for db in route_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            for rev in (
                "20261020_0040",
                "20261020_0041",
                "20261020_0042",
                "20261020_0043",
                "20261110_0055",
            ):
                script.get_revision(rev).module.upgrade()
        yield db


case = route_case


def snapshot(case, session):
    task = session.get(UserTask, case.task_id)
    state = PreferenceState.model_validate(task.preference_state)
    request = search_request_for_preferences(state)
    result = rank_search_result(
        state,
        search_listings(
            session,
            request,
            excluded_listing_ids=state.consultation.listing_feedback.rejected_listing_ids,
        ),
    )
    stamp = datetime.now(UTC)
    run = RentalWorkflowRun(
        task_id=task.id,
        client_message_id="SPEC054-fixture-" + uuid4().hex,
        request_hash="c" * 64,
        expected_preference_revision=state.revision,
        resulting_preference_revision=state.revision,
        status="completed",
        phase="completed",
        max_tool_calls=4,
        tool_calls_used=0,
        time_budget_ms=15000,
        deadline_at=stamp + timedelta(seconds=15),
        completed_at=stamp,
        response_payload={"fixture": True},
    )
    session.add(run)
    session.flush()
    decision = AdvisorDecision(
        action="preview",
        candidate_ids=tuple(str(v.listing_id) for v in result.listings[:3]),
        preference_revision=state.revision,
        summary="Explicit synthetic candidate preview, NOT live model advice",
    )
    return RecommendationService(session).build_and_store(
        user_id=case.owner,
        task_id=task.id,
        workflow_run_id=run.id,
        state=state,
        search_request=request,
        search_result=result,
        advisor=decision,
    )


def rejection(experience, **changes):
    args = {
        "client_request_id": uuid4(),
        "listing_id": experience.search_result.listings[0].listing_id,
        "source_snapshot_id": experience.binding.snapshot_id,
        "expected_preference_revision": experience.binding.preference_revision,
        "expected_feedback_revision": experience.binding.feedback_revision,
        "action": "reject",
    }
    args.update(changes)
    return ListingFeedbackRequest(**args)


def test_old_advisor_policy_is_historical_without_rewriting_the_saved_snapshot(case):
    with Session(case.engine) as s, s.begin():
        experience=snapshot(case,s)
        row=s.get(RentalRecommendationSnapshot,experience.binding.snapshot_id)
        row.response_payload={**row.response_payload,'advisor':{**row.response_payload['advisor'],'policy_version':'advisor-policy-v7'}}
        s.flush()
        preserved=json.dumps(row.response_payload,sort_keys=True)
        current=RecommendationService(s).current(user_id=case.owner,task_id=case.task_id)
        assert current.binding.context_current is False
        assert current.advisor.policy_version=='advisor-policy-v7'
        assert json.dumps(row.response_payload,sort_keys=True)==preserved


def test_only_this_candidate_excluded_before_counts_and_no_fact_or_memory_inference(
    case,
):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        task = s.get(UserTask, case.task_id)
        before = PreferenceState.model_validate(task.preference_state)
        request = rejection(experience, reason="不喜欢整个Clementi? 只是这套不合适")
        view = ListingFeedbackService(s).apply(case.owner, task.id, request)
        after = PreferenceState.model_validate(task.preference_state)
        assert after.values == before.values and after.revision == before.revision == 1
        assert task.conversation_turn_sequence == 0 and view.feedback_revision == 1
        assert s.get(RenterPreferenceMemory, case.owner) is None
        query = search_request_for_preferences(after)
        generic = search_listings(s, query)
        result = search_listings(
            s,
            query,
            excluded_listing_ids=after.consultation.listing_feedback.rejected_listing_ids,
        )
        assert generic.total == 11 and result.total == 10
        assert request.listing_id not in {v.listing_id for v in result.listings}
        assert len(result.listings) == 10  # not post-display/TopN hiding
        with pytest.raises(RentalPreferenceNotFoundError):
            RecommendationService(s).current(user_id=case.owner, task_id=task.id)
        refreshed = snapshot(case, s)
        assert refreshed.binding.feedback_revision == 1 and request.listing_id not in {
            v.listing_id for v in refreshed.search_result.listings
        }
        other = UserTask(
            user_id=case.owner,
            task_type="find_home",
            title="Same renter independent task",
            state={},
            preference_state=before.model_dump(mode="json"),
            preference_revision=1,
        )
        s.add(other)
        s.flush()
        assert ListingFeedbackService(s).view(case.owner, other.id).rejected == ()


def test_exact_replay_nonce_drift_and_undo_do_not_resurrect_old_snapshot(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        request = rejection(experience)
        service = ListingFeedbackService(s)
        first = service.apply(case.owner, case.task_id, request)
        replay = service.apply(case.owner, case.task_id, request)
        assert (
            replay.replayed and replay.applied_revision == first.applied_revision == 1
        )
        assert (
            s.scalar(
                select(func.count())
                .select_from(ListingFeedbackEvent)
                .where(ListingFeedbackEvent.task_id == case.task_id)
            )
            == 1
        )
        with pytest.raises(FeedbackConflictError):
            service.apply(
                case.owner,
                case.task_id,
                request.model_copy(update={"reason": "different reason"}),
            )
        view = service.apply(
            case.owner,
            case.task_id,
            ListingFeedbackRequest(
                client_request_id=uuid4(),
                listing_id=request.listing_id,
                action="restore",
                expected_preference_revision=1,
                expected_feedback_revision=1,
            ),
        )
        assert view.rejected == () and view.feedback_revision == 2
        assert (
            s.scalar(
                select(func.count())
                .select_from(ListingFeedbackEvent)
                .where(ListingFeedbackEvent.task_id == case.task_id)
            )
            == 2
        )
        with pytest.raises(RentalPreferenceNotFoundError):
            RecommendationService(s).current(user_id=case.owner, task_id=case.task_id)
        current = snapshot(case, s)
        assert current.binding.feedback_revision == 2


def test_reason_is_task_feedback_not_a_new_requirement(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        request = rejection(experience)
        service = ListingFeedbackService(s)
        service.apply(case.owner, case.task_id, request)
        state = s.get(UserTask, case.task_id).preference_state
        view = service.apply(
            case.owner,
            case.task_id,
            ListingFeedbackRequest(
                client_request_id=uuid4(),
                listing_id=request.listing_id,
                action="explain",
                reason="不喜欢这种房型",
                expected_preference_revision=1,
                expected_feedback_revision=1,
            ),
        )
        assert (
            view.feedback_revision == 2 and view.rejected[0].reason == "不喜欢这种房型"
        )
        assert (
            s.get(UserTask, case.task_id).preference_state["values"] == state["values"]
        )
        assert s.get(RenterPreferenceMemory, case.owner) is None


def test_other_owner_unshown_candidate_and_stale_context_are_blocked(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        request = rejection(experience)
        service = ListingFeedbackService(s)
        with pytest.raises(FeedbackNotFoundError):
            service.apply("another-tenant", case.task_id, request)
        hidden = next(
            v
            for v in case.ids
            if v not in {x.listing_id for x in experience.search_result.listings}
        )
        with pytest.raises(FeedbackNotFoundError):
            service.apply(
                case.owner, case.task_id, rejection(experience, listing_id=hidden)
            )
        with pytest.raises(FeedbackConflictError):
            service.apply(
                case.owner,
                case.task_id,
                rejection(experience, expected_preference_revision=0),
            )
        service.apply(case.owner, case.task_id, request)
        with pytest.raises(FeedbackConflictError):
            service.apply(case.owner, case.task_id, rejection(experience))


def test_queued_route_pool_and_old_client_feedback_fence(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
    old_id = start(case)
    with Session(case.engine) as s, s.begin():
        ListingFeedbackService(s).apply(case.owner, case.task_id, rejection(experience))
    provider = FixtureProvider()
    run_routes(case, provider)
    assert provider.calls == 0
    with Session(case.engine) as s, s.begin():
        service = AdvisorRouteService(s)
        assert not service.fence(s.get(AdvisorRouteBatch, old_id))
        with pytest.raises(CommuteConflictError):
            service.start(user_id=case.owner, request=route_request(case))
        current = service.start(
            user_id=case.owner,
            request=route_request(case).model_copy(update={"feedback_revision": 1}),
        )
        assert str(experience.search_result.listings[0].listing_id) not in current.pool
        assert (
            len(current.pool) == 10
            and service.progress(current)["feedback_revision"] == 1
        )


def test_feedback_arriving_during_provider_call_cannot_publish_old_routes(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
    old_id = start(case)

    def reject_in_flight():
        with Session(case.engine) as s, s.begin():
            ListingFeedbackService(s).apply(
                case.owner, case.task_id, rejection(experience)
            )

    provider = FixtureProvider(callback=reject_in_flight)
    run_routes(case, provider)
    assert provider.calls == 1
    with Session(case.engine) as s:
        old = s.get(AdvisorRouteBatch, old_id)
        assert old.snapshot_id is None and not AdvisorRouteService(s).fence(old)
        caches = s.scalars(
            select(CommuteRouteCache).where(CommuteRouteCache.task_id == case.task_id)
        ).all()
        assert all(v.stale for v in caches)


def test_stale_snapshot_builder_cannot_rebind_old_pool_as_new_feedback(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        task = s.get(UserTask, case.task_id)
        old = PreferenceState.model_validate(task.preference_state)
        query = search_request_for_preferences(old)
        result = search_listings(s, query)
        ListingFeedbackService(s).apply(case.owner, task.id, rejection(experience))
        with pytest.raises(RentalPreferenceRevisionConflictError):
            RecommendationService(s).build_and_store(
                user_id=case.owner,
                task_id=task.id,
                workflow_run_id=uuid4(),
                state=old,
                search_request=query,
                search_result=result,
            )
        task.state = {
            "searchSession": {"recommendation": experience.model_dump(mode="json")}
        }
        assert (
            UserTaskService(s).get(case.owner, task.id).state["searchSession"] is None
        )
        forged = experience.model_dump(mode="json")
        forged["binding"]["feedback_revision"] = 1
        task.state = {"searchSession": {"recommendation": forged}}
        assert (
            UserTaskService(s).get(case.owner, task.id).state["searchSession"] is None
        )


def test_two_tabs_cannot_commit_different_feedback_on_same_base(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
    barrier = Barrier(2)

    def write(index):
        with Session(case.engine) as s:
            barrier.wait()
            try:
                ListingFeedbackService(s).apply(
                    case.owner,
                    case.task_id,
                    rejection(
                        experience,
                        listing_id=experience.search_result.listings[index].listing_id,
                    ),
                )
                s.commit()
                return "saved"
            except FeedbackConflictError:
                s.rollback()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, i) for i in (0, 1)]
        assert sorted(f.result(timeout=20) for f in futures) == ["conflict", "saved"]


def test_actual_http_route_auth_replay_and_private_audit(case):
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)

    def sessions():
        with Session(case.engine) as s:
            yield s

    app.dependency_overrides[user_task_session] = sessions
    client = TestClient(app)
    url = f"/api/v1/user-tasks/{case.task_id}/listing-feedback"
    try:
        assert client.get(url).status_code == 401
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject="other-tenant", claims={}
        )
        assert client.get(url).status_code == 404
        app.dependency_overrides[verify_access_token] = lambda: AuthenticatedPrincipal(
            subject=case.owner, claims={}
        )
        payload = rejection(experience).model_dump(mode="json")
        assert client.post(url, json=payload).status_code == 200
        assert client.post(url, json=payload).json()["replayed"] is True
        assert (
            client.post(
                url, json={**payload, "client_request_id": str(uuid4())}
            ).status_code
            == 409
        )
        assert client.post(url, json={**payload, "user_id": "other"}).status_code == 422
        with Session(case.engine) as s:
            assert s.scalar(
                text(
                    "SELECT relrowsecurity FROM pg_class WHERE oid='listing_feedback_events'::regclass"
                )
            )
            for role in ("anon", "authenticated"):
                if s.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname=:r"), {"r": role}
                ):
                    assert not s.scalar(
                        text(
                            "SELECT has_table_privilege(:r,'listing_feedback_events','SELECT')"
                        ),
                        {"r": role},
                    )
            script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
            with (
                Operations.context(MigrationContext.configure(s.connection())),
                pytest.raises(RuntimeError, match="populated listing feedback"),
            ):
                script.get_revision("20261020_0043").module.downgrade()
    finally:
        app.dependency_overrides.clear()


def test_expired_recommendation_is_not_authority_for_new_rejection(case):
    from api.persistence.models import RentalRecommendationSnapshot

    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        row = s.get(RentalRecommendationSnapshot, experience.binding.snapshot_id)
        row.response_payload = {
            **row.response_payload,
            "binding": {
                **row.response_payload["binding"],
                "expires_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
            },
        }
        s.flush()
        with pytest.raises(FeedbackConflictError):
            ListingFeedbackService(s).apply(
                case.owner, case.task_id, rejection(experience)
            )
        assert (
            s.scalar(
                select(func.count())
                .select_from(ListingFeedbackEvent)
                .where(ListingFeedbackEvent.task_id == case.task_id)
            )
            == 0
        )


def test_downgrade_refuses_zero_revision_json_written_by_new_contract(engine):
    schema = "feedback_rollback_" + uuid4().hex
    script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(text(f'SET LOCAL search_path TO "{schema}",public'))
            conn.execute(
                text(
                    "CREATE TABLE user_tasks(preference_state jsonb); CREATE TABLE rental_preference_turns(preference_state jsonb); CREATE TABLE rental_recommendation_snapshots(response_payload jsonb); CREATE TABLE listing_feedback_events(id int)"
                )
            )
            conn.execute(
                text("INSERT INTO user_tasks VALUES (CAST(:payload AS jsonb))"),
                {
                    "payload": json.dumps(
                        {"consultation": {"listing_feedback": {"revision": 0}}}
                    )
                },
            )
            with (
                Operations.context(MigrationContext.configure(conn)),
                pytest.raises(RuntimeError, match="populated listing feedback"),
            ):
                script.get_revision("20261020_0043").module.downgrade()
            conn.execute(text("DELETE FROM user_tasks"))
            conn.execute(
                text(
                    "INSERT INTO rental_recommendation_snapshots VALUES (CAST(:payload AS jsonb))"
                ),
                {"payload": json.dumps({"binding": {"feedback_revision": 0}})},
            )
            with (
                Operations.context(MigrationContext.configure(conn)),
                pytest.raises(RuntimeError, match="populated listing feedback"),
            ):
                script.get_revision("20261020_0043").module.downgrade()
            conn.execute(text("DELETE FROM rental_recommendation_snapshots"))
            with Operations.context(MigrationContext.configure(conn)):
                script.get_revision("20261020_0043").module.downgrade()
            assert (
                conn.scalar(
                    text("SELECT to_regclass(:table)"),
                    {"table": schema + ".listing_feedback_events"},
                )
                is None
            )
        finally:
            tx.rollback()


def test_normal_chat_rematch_preserves_feedback_and_queries_filtered_pool(
    case, monkeypatch
):
    from dataclasses import replace
    from types import SimpleNamespace

    import jwt
    from rental_chat_test_support import AUDIENCE, ISSUER, KEY
    from sqlalchemy.orm import sessionmaker

    from api.config import settings
    from api.llm.contracts import GenerationResult, GenerationUsage
    from api.llm.releases import environment_release
    from api.persistence.models import RentalWorkflowEvent, RentalWorkflowToolRun
    from api.routes import rental_chat

    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        request = rejection(experience)
        ListingFeedbackService(s).apply(case.owner, case.task_id, request)

    class Runtime:
        def __init__(self,_release):self.calls=0
        def generate_structured(self,**kwargs):
            from api.domain.conversation_agent import AgentStep
            self.calls+=1
            step=({'action':'tools','calls':[{'tool':'listings.search'}]} if self.calls==1 and kwargs.get('schema_name')!='rental_agent_answer_review'
                  else {'action':'answer','reply':'已按现有需求和排除反馈重新比较，尚未确认完整匹配。'})
            return SimpleNamespace(value=AgentStep.model_validate(step),generation=GenerationResult(content='{}',model='NOT_LIVE_PROVIDER',usage=GenerationUsage()),fallback_used=False)

    factory = sessionmaker(bind=case.engine, expire_on_commit=False)
    for name, value in {
        "JWT_TRUSTED_ISSUER": ISSUER,
        "JWT_TRUSTED_AUDIENCE": AUDIENCE,
        "JWT_SIGNATURE_ALGORITHM": "HS256",
        "JWT_VERIFICATION_KEY": KEY,
        "LISTING_SEARCH_PERMISSION": "listing:search",
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(rental_chat, "SessionFactory", factory)
    monkeypatch.setattr(rental_chat, "AgentRuntime", Runtime)
    monkeypatch.setattr(
        rental_chat,
        "resolve_agent_release_plan",
        lambda *_a, **_k: SimpleNamespace(
            served=replace(
                environment_release(),
                policy={**environment_release().policy, "max_calls_per_turn": 1},
            ),
            rollout_id=None,
            mode=None,
            shadow=None,
        ),
    )
    token = jwt.encode(
        {
            "sub": case.owner,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            "permissions": ["listing:search"],
        },
        KEY,
        algorithm="HS256",
    )
    response = TestClient(app).post(
        "/api/v1/rental-chat",
        headers={"Authorization": "Bearer " + token},
        json={
            "task_id": str(case.task_id),
            "client_message_id": "SPEC054-normal-rematch",
            "base_preference_revision": 1,
            "message": "请按当前需求重新匹配并推荐房源",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (
        body["preference_revision"] == 2
        and body["preference_state"]["consultation"]["listing_feedback"]["revision"]
        == 1
    )
    assert body["recommendation"]["binding"]["feedback_revision"] == 1
    assert str(request.listing_id) not in {
        r["listing_id"] for r in body["recommendation"]["search_result"]["listings"]
    }
    with Session(case.engine) as s:
        run = s.scalar(
            select(RentalWorkflowRun).where(
                RentalWorkflowRun.task_id == case.task_id,
                RentalWorkflowRun.client_message_id == "SPEC054-normal-rematch",
            )
        )
        search = s.scalar(
            select(RentalWorkflowToolRun).where(
                RentalWorkflowToolRun.run_id == run.id,
                RentalWorkflowToolRun.tool_name == "listings.search",
            )
        )
        assert search.result["total"] == 10  # Candidate count is not fully-qualified eligibility.
        assert str(request.listing_id) not in {str(x["listing_id"]) for x in search.result["listings"]}
        event = s.scalar(
            select(RentalWorkflowEvent).where(
                RentalWorkflowEvent.run_id == run.id,
                RentalWorkflowEvent.event_type == "agent.started",
            )
        )
        assert event.payload["policy"].startswith("conversation-agent-")


def test_positive_feedback_cold_replay_reason_and_reversal(case):
    from api.domain.feedback_context import feedback_context
    with Session(case.engine) as s, s.begin():
        experience = snapshot(case, s)
        service = ListingFeedbackService(s)
        before = PreferenceState.model_validate(s.get(UserTask, case.task_id).preference_state)
        request = rejection(experience, action="like", reason="喜欢这套的独卫，但还没有决定其他房源是否必须独卫")
        result = service.apply(case.owner, case.task_id, request)
        assert result.liked[0].listing_id == request.listing_id
        assert result.rejected == ()
        assert service.apply(case.owner, case.task_id, request).replayed
        after = PreferenceState.model_validate(s.get(UserTask, case.task_id).preference_state)
        assert after.values == before.values and after.revision == before.revision
        assert after.consultation.listing_feedback.liked_listing_ids == (request.listing_id,)
        assert feedback_context(after)['recent'][0]['reason'] == request.reason
        assert 'listing_id' not in feedback_context(after)['recent'][0]
    with Session(case.engine) as s, s.begin():
        service = ListingFeedbackService(s)
        assert service.view(case.owner, case.task_id).liked[0].reason == request.reason
        state = PreferenceState.model_validate(s.get(UserTask, case.task_id).preference_state)
        assert state.consultation.listing_feedback.notes[0].disposition == 'liked'
        with pytest.raises(FeedbackConflictError):
            service.apply(case.owner, case.task_id, rejection(experience, action='like'))
        undone = service.apply(case.owner, case.task_id, ListingFeedbackRequest(
            client_request_id=uuid4(), listing_id=request.listing_id, action='unlike',
            expected_preference_revision=before.revision, expected_feedback_revision=1))
        assert undone.liked == () and undone.feedback_revision == 2
        assert s.get(RenterPreferenceMemory, case.owner) is None
        state = PreferenceState.model_validate(s.get(UserTask, case.task_id).preference_state)
        assert not state.consultation.listing_feedback.notes


def test_reject_clears_interest_and_feedback_context_tracks_latest_reason(case):
    with Session(case.engine) as s, s.begin():
        service = ListingFeedbackService(s)
        experience = snapshot(case, s)
        request = rejection(experience, action='like')
        service.apply(case.owner, case.task_id, request)
        current = snapshot(case, s)
        service.apply(case.owner, case.task_id, rejection(current,
            listing_id=request.listing_id, reason='刚发现这套不合适，并非不喜欢整个地区'))
        view = service.view(case.owner, case.task_id)
        assert not view.liked and view.rejected[0].listing_id == request.listing_id
        state = PreferenceState.model_validate(s.get(UserTask, case.task_id).preference_state)
        assert state.consultation.listing_feedback.notes[0].disposition == 'rejected'


def test_chat_rejection_uses_existing_writer_and_same_turn_search(case):
    from types import SimpleNamespace

    from api.services.rental_chat_feedback import (
        ChatListingFeedback,
        apply_chat_feedback,
    )
    with Session(case.engine) as session, session.begin():
        current = snapshot(case, session)
        listing_id = current.search_result.listings[0].listing_id
        original = PreferenceState.model_validate(session.get(UserTask, case.task_id).preference_state)
        message = '这套不考虑了，房间太小，不是排斥整个区域。'
        tools = SimpleNamespace(user_id=case.owner, task_id=case.task_id, state=original,
            original=original, historical_listing_ids={listing_id}, message=message, message_id=uuid4().hex)
        result = apply_chat_feedback(session, tools, ChatListingFeedback(listing_id=listing_id, quote=message))
        assert result['feedback_revision'] == 1
        assert apply_chat_feedback(session, tools, ChatListingFeedback(listing_id=listing_id, quote=message))['replayed']
        assert listing_id in tools.state.consultation.listing_feedback.rejected_listing_ids
        assert tools.original.consultation.listing_feedback == tools.state.consultation.listing_feedback
        assert tools.state.values == original.values
    with Session(case.engine) as session, session.begin():
        view = ListingFeedbackService(session).view(case.owner, case.task_id)
        assert view.rejected[0].reason == message
        state = PreferenceState.model_validate(session.get(UserTask, case.task_id).preference_state)
        found = search_listings(session, search_request_for_preferences(state),
            excluded_listing_ids=state.consultation.listing_feedback.rejected_listing_ids)
        assert listing_id not in {r.listing_id for r in found.listings}


@pytest.mark.parametrize('message,quote,owned', [
    ('如果这套不考虑了怎么办？', '这套不考虑了', True),
    ('他说“这套不考虑了”', '这套不考虑了', True),
    ('这套不考虑了', '这套不考虑了', False),
    ('这套可以', '这套不考虑了', True),
    ('我刚才为什么排除那条房源', '排除那条房源', True),
])
def test_chat_feedback_rejects_unowned_or_nonassertive_proposal(case, message, quote, owned):
    from types import SimpleNamespace

    from api.services.rental_chat_feedback import (
        ChatListingFeedback,
        apply_chat_feedback,
    )
    listing_id = uuid4()
    tools = SimpleNamespace(message=message, historical_listing_ids={listing_id} if owned else set())
    with Session(case.engine) as session, session.begin(), pytest.raises(ValueError, match='CURRENT_OWNED'):
        apply_chat_feedback(session, tools, ChatListingFeedback(listing_id=listing_id, quote=quote))


def test_historical_rejection_survives_new_turn_without_authorizing_stale_likes(case):
    with Session(case.engine) as session, session.begin():
        shown = snapshot(case, session)
        request = rejection(shown)
        task = session.get(UserTask, case.task_id)
        state = PreferenceState.model_validate(task.preference_state)
        task.preference_revision += 1
        task.preference_state = state.model_copy(update={'revision': task.preference_revision}).model_dump(mode='json')
        request = request.model_copy(update={'expected_preference_revision': task.preference_revision})
        service = ListingFeedbackService(session)
        with pytest.raises(FeedbackConflictError):
            service.apply(case.owner, case.task_id, request)
        result = service.apply(case.owner, case.task_id, request, historical_rejection=True)
        assert result.feedback_revision == 1
        assert service.apply(case.owner, case.task_id, request, historical_rejection=True).replayed
        like = request.model_copy(update={'client_request_id': uuid4(), 'action': 'like', 'expected_feedback_revision': 1})
        with pytest.raises(FeedbackNotFoundError):
            service.apply(case.owner, case.task_id, like, historical_rejection=True)
