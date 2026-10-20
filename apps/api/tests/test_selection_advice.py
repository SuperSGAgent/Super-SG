"""Counterexamples: sort order and valid JSON are not tenant-fit evidence."""

from test_advisor_ranking import candidate, inventory, preferences

from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import PreferenceValue
from api.domain.selection_advice import selection_advice


def advice(state, *rows, action="recommend", displayed=None):
    ranked = rank_search_result(state, inventory(*rows))
    return selection_advice(
        action=action,
        result=ranked,
        displayed_ids=displayed
        if displayed is not None
        else {r.listing_id for r in ranked.listings[:3]},
    )


def test_sole_verified_primary_is_bounded_not_a_claim_over_unknowns():
    best, alternative, pending = (
        candidate("SOFT_MATCH", "SOFT_MATCH"),
        candidate(),
        candidate("UNKNOWN", "UNKNOWN"),
    )
    result = advice(preferences(), best, alternative, pending)
    assert result.first_choice_id == best.listing_id
    assert result.reason_code == "SOLE_VERIFIED_OPTION"
    assert result.alternative_ids == (alternative.listing_id,)
    assert len(result.compared_candidate_ids) == 3 and result.evidence
    assert result.compared_fact_revisions[str(best.listing_id)] == str(
        best.observation_id
    )
    assert "不证明" in result.summary and "暂不选择" in result.summary


def test_equal_evidence_never_turns_uuid_order_into_a_winner():
    a, b = candidate("SOFT_MATCH", "SOFT_MATCH"), candidate("SOFT_MATCH", "SOFT_MATCH")
    for rows in ((a, b), (b, a)):
        result = advice(preferences(), *rows)
        assert result.status == "withheld" and result.first_choice_id is None
        assert result.reason_code == "EQUIVALENT_EVIDENCE"


def test_preview_pending_and_tradeoff_only_never_force_first_choice():
    row = candidate("SOFT_MATCH", "SOFT_MATCH")
    assert (
        advice(preferences(), row, action="preview").reason_code
        == "NOT_A_RECOMMENDATION"
    )
    assert advice(preferences(), candidate()).first_choice_id is None
    assert (
        advice(preferences(), candidate("UNKNOWN", "UNKNOWN")).first_choice_id is None
    )
    assert (
        advice(
            preferences(hard=True), candidate("HARD_PASS", "HARD_FAIL")
        ).first_choice_id
        is None
    )


def test_stale_or_unreferenced_criteria_and_hidden_leader_fail_closed():
    row = candidate("SOFT_MATCH", "SOFT_MATCH")
    ranked = rank_search_result(preferences(), inventory(row))
    best = ranked.listings[0]
    for patch in (
        {"freshness": "stale"},
        {"evidence_ref": None},
        {"fact_revision": None},
    ):
        criteria = tuple(
            c.model_copy(update=patch) for c in best.advisor_evaluation.criteria
        )
        changed = best.model_copy(
            update={
                "advisor_evaluation": best.advisor_evaluation.model_copy(
                    update={"criteria": criteria}
                )
            }
        )
        result = selection_advice(
            action="recommend",
            result=ranked.model_copy(update={"listings": (changed,)}),
            displayed_ids={best.listing_id},
        )
        assert result.reason_code == "INSUFFICIENT_EVIDENCE"
    assert advice(preferences(), row, displayed=set()).first_choice_id is None


def test_explicit_price_priority_with_actual_advantage_not_cheapest_by_default():
    state = preferences()
    state.values += (
        PreferenceValue(
            field="priority",
            value="price",
            strength="soft",
            source_message_id="user-priority",
            evidence_text="价格最重要",
        ),
    )
    rows = tuple(candidate("SOFT_MATCH", "SOFT_MATCH") for _ in range(2))
    # Verified period evidence is required by the existing price ranking policy.
    from api.domain.rental_candidate_evidence import CandidateEvidence

    priced = []
    for index, row in enumerate(rows):
        row = row.model_copy(update={"monthly_rent_sgd": 1000 + index * 300})
        priced.append(
            row.model_copy(
                update={
                    "advisor_evidence": CandidateEvidence(monthly_status="verified")
                }
            )
        )
    result = advice(state, *priced)
    assert result.first_choice_id == priced[0].listing_id
    assert result.reason_code == "EXPLICIT_PRIORITY_ADVANTAGE"
    assert result.evidence[-1].preference_evidence_ref == "turn:user-priority:priority"
    assert advice(preferences(), *priced).first_choice_id is None


def test_hidden_equal_competitor_is_not_ignored_by_display_limit():
    rows = tuple(candidate("SOFT_MATCH", "SOFT_MATCH") for _ in range(4))
    result = advice(preferences(), *rows, displayed={r.listing_id for r in rows[:3]})
    assert result.first_choice_id is None and len(result.compared_candidate_ids) == 4
