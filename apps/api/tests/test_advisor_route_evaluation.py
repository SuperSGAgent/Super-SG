"""Route overlays must update aggregate truth, not only per-criterion text."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_advisor_ranking import inventory
from test_progressive_recommendations import _listing
from test_rental_constraint_fidelity import preference

from api.commute.advisor_evaluation import apply_route_evidence
from api.domain.preferences import PreferenceState
from api.domain.search import CandidateEligibility


@pytest.mark.parametrize("strength", ["hard", "soft"])
def test_fresh_route_replaces_unknown_and_recomputes_screening_summary(strength):
    state = PreferenceState(
        revision=1, values=(preference("commute.max_minutes", 30, strength),)
    )
    row = _listing(eligibility=CandidateEligibility.NEEDS_CONFIRMATION, rent=1300)
    # Other conditions absent: a verified passing route can now discharge this requirement.
    original = inventory(row)
    route = SimpleNamespace(id=uuid4(), status="available", total_seconds=600)
    result = apply_route_evidence(state, original, {row.listing_id: route})
    assert len(result.listings) == 1
    screening = result.listings[0].screening
    assert screening.overall_hard_outcome == (
        "HARD_PASS" if strength == "hard" else "NO_HARD_CRITERIA"
    )
    assert screening.soft_summary["match_count"] == (1 if strength == "soft" else 0)
    assert screening.soft_summary["unsupported_count"] == 0
    assert result.listings[0].advisor_group == "primary"
    type(original).model_validate(result.model_dump(mode="json"))
    assert original.listings[0].screening.decisions == row.screening.decisions
