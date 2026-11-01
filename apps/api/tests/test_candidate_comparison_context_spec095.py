"""Live comparison entry point must pass the same accepted criteria to producer."""
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_price_evidence import household
from test_rental_price_evidence import room as source_room

from api.persistence.models import ListingSearchDocument
from api.services import candidate_evaluation as service


@pytest.mark.parametrize("text,amount,party,expected", [
    ("三个人住1800一个月，单人价格请询问。", 1800, 1, "unknown"),
    ("3人住1800一个月，单人价格请询问。", 1800, 1, "unknown"),
    ("两个人住1200一个月。", 1200, 1, "unknown"),
    ("一个人住900一个月。", 900, 1, "pass"),
    ("两个人住1200一个月。", 1200, 2, "pass"),
    ("普通房1300/月。", 1300, 1, "pass"),
])
def test_actual_comparison_entry_retains_compatible_price_without_search_request(
    monkeypatch, text, amount, party, expected,
):
    state = household(party)
    row = source_room(description=text, price=Decimal(amount))
    doc = ListingSearchDocument(listing_id=row.listing_id, observation_id=row.observation_id,
        title=row.title, description=text, listing_type="room", monthly_rent_sgd=Decimal(amount),
        field_statuses={"monthly_rent_sgd": {"status": "PRESENT"}})
    task = SimpleNamespace(preference_state=state.model_dump(mode="json"), preference_revision=state.revision)

    class ReadSession:
        def scalar(self, query):
            return state.revision if query.column_descriptions[0]["name"] == "preference_revision" else task

        def scalars(self, query):
            return SimpleNamespace(all=lambda: [doc])

    monkeypatch.setattr(service, "_projection_metadata", lambda session: SimpleNamespace(catalog_revision="catalog-test"))
    monkeypatch.setattr(service, "load_candidate_evidence", lambda session, docs: {row.listing_id: row.advisor_evidence})
    result = service.evaluate_task_candidates(ReadSession(), owner="owner", task_id=uuid4(),
        expected_revision=state.revision, listing_ids=(row.listing_id,))
    budget = next(c for c in result[0].criteria if c.criterion.value == "budget.max_monthly_sgd")
    assert budget.result == expected


@pytest.mark.parametrize("kind", ["stale", "legacy_policy", "foreign", "listing", "observation"])
def test_actual_http_assessment_conflict_is_safe_409_not_internal_500(monkeypatch, kind):
    from contextlib import nullcontext

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from test_candidate_authority_spec095 import context, room

    from api.domain.rental_decision import assess_candidate, assessment_input
    from api.platform.capabilities import CapabilityRegistry
    from api.routes import rental_chat
    from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
    from api.services.recommendations import RecommendationService

    task_id, run_id = uuid4(), uuid4()
    row = room(description="一个人住900一个月。", price=Decimal(900))
    ctx = context().model_copy(update={"task_id": str(task_id), "owner_id": "foreign" if kind == "foreign" else "owner"})
    decision = assess_candidate(assessment_input(row), ctx)
    if kind in {"stale", "legacy_policy"}:
        decision = decision.model_copy(update={"assessment_policy_version": "rental-candidate-assessment-v1" if kind == "legacy_policy" else None})
    elif kind in {"listing", "observation"}:
        decision = decision.model_copy(update={kind + "_id": str(uuid4())})

    def run_turn(**kwargs):
        return RecommendationService._decisions((row,), ctx.state, {str(row.listing_id): decision},
            owner_id="owner", task_id=task_id, catalog_revision="catalog-test")

    monkeypatch.setattr(rental_chat, "SessionFactory", SimpleNamespace(begin=lambda: nullcontext(object())))
    monkeypatch.setattr(rental_chat, "RentalPreferenceService", lambda session: SimpleNamespace(
        prepare=lambda **kwargs: SimpleNamespace(replay_response=None, request_hash="a" * 64)))
    monkeypatch.setattr(rental_chat, "RentalWorkflowService", lambda session: SimpleNamespace(
        start=lambda **kwargs: SimpleNamespace(run=SimpleNamespace(id=run_id, status="running"))))
    release = SimpleNamespace(id=uuid4(), policy={}, managed=False)
    monkeypatch.setattr(rental_chat, "resolve_agent_release_plan", lambda *args, **kwargs: SimpleNamespace(served=release))
    monkeypatch.setattr(CapabilityRegistry, "for_task", lambda *args, **kwargs: SimpleNamespace(run_turn=run_turn))
    failures = []
    monkeypatch.setattr(rental_chat, "_fail_workflow", lambda *args, **kwargs: failures.append(kwargs))
    app = FastAPI()
    app.include_router(rental_chat.router)
    app.dependency_overrides[authorize_listing_search] = lambda: AuthenticatedPrincipal("owner", {})
    with TestClient(app) as client:
        response = client.post("/api/v1/rental-chat", json={"task_id": str(task_id),
            "client_message_id": "conflict-case", "base_preference_revision": 0, "message": "比较已有房源"})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "PREFERENCE.REVISION_CONFLICT"
    assert failures and failures[-1]["retryable"] is False
