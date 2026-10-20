from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_advisor_ranking import inventory
from test_advisor_routes_postgres import case, engine, start  # noqa: F401
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.commute.advisor_evaluation import apply_route_evidence
from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.persistence.models import AdvisorRouteBatch
from api.services.advisor_routes import AdvisorRouteService
from api.services.recommendations import RecommendationService


@pytest.mark.parametrize("strength", ["hard", "soft"])
@pytest.mark.parametrize("seconds", [1800, 2952])
def test_available_route_is_never_unconditional_satisfied_fact(strength, seconds):
    now = datetime.now(UTC)
    state = PreferenceState(
        revision=1, values=(preference("commute.max_minutes", 45, strength),)
    )
    row = _listing(rent=1300, eligibility="needs_confirmation")
    row = row.model_copy(update={"advisor_evidence": CandidateEvidence(monthly_status="verified", privacy="private_room")})
    route = SimpleNamespace(
        id=uuid4(),
        status="available",
        total_seconds=seconds,
        queried_at=now,
        travel_at=now,
        timezone="Asia/Singapore",
        mode="transit",
        walking_seconds=120,
        transfers=1,
    )
    ranked = apply_route_evidence(
        state, inventory(row), {row.listing_id: route}, estimated=True
    )
    card = RecommendationService._candidate(
        ranked.listings[0], route, route_validated=True
    )
    assert card.route_evidence_id == route.id
    assert all("出发" not in text and "步行" not in text for text in card.satisfied)
    commute_claims = [s for s in card.satisfied if "通勤" in s]
    if strength == "soft" and seconds <= 45 * 60:
        assert commute_claims == ["参考通勤估算在期望范围内（非实时保证）"]
    else:
        assert commute_claims == []
    if strength == "soft" and seconds > 45 * 60:
        assert any("通勤" in text for text in card.tradeoffs)


def test_older_advice_receipt_is_stale_without_rewriting_stored_history(case):  # noqa: F811
    batch_id = start(case)
    with Session(case.engine) as s, s.begin():
        batch = s.get(AdvisorRouteBatch, batch_id)
        assert AdvisorRouteService(s).fence(batch)
        query = dict(batch.query)
        query.pop("advice_version")
        batch.query = query
        s.flush()
        assert not AdvisorRouteService(s).fence(batch)
        view = AdvisorRouteService(s).progress(batch)
        assert view["status"] == "stale" and view["recommendation"] is None
        assert batch.query == query and batch.status == "queued"
