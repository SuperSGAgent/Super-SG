from datetime import UTC, datetime
from decimal import Decimal

from test_progressive_recommendations import _listing

from api.domain.advisor_ranking import (
    SCORE_VERSION,
    ordinal_utility,
    rank_search_result,
)
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.screening import CriterionDecision
from api.domain.search import CandidateEligibility, ListingSearchResult


def preferences(cooking="primary", bath="nice_to_have", hard=False):
    return PreferenceState(
        revision=1,
        values=tuple(
            PreferenceValue(
                field=f,
                value=True,
                strength="hard" if hard else "soft",
                importance=i,
                source_message_id="u",
                evidence_text="必须做饭和独卫",
            )
            for f, i in (
                ("cooking.required", cooking),
                ("private_bathroom.required", bath),
            )
        ),
    )


def candidate(cook="SOFT_MATCH", bath="SOFT_MISS"):
    row = _listing(eligibility=CandidateEligibility.ELIGIBLE, rent=1300)
    decisions = tuple(
        CriterionDecision(
            criterion_id="preference:" + field,
            kind="HARD" if result.startswith("HARD") else "SOFT",
            type=attr,
            operator="EQUAL",
            target=True,
            status=result,
            rule_id="test",
            rule_set_version="m05-search-v1",
            listing_id=row.listing_id,
            observation_id=row.observation_id,
            evidence={
                "field": attr,
                "normalized_value": None
                if result == "UNKNOWN"
                else result in ("HARD_PASS", "SOFT_MATCH"),
                "field_status": "MISSING" if result == "UNKNOWN" else "PRESENT",
                "normalization_provenance_reference": "observation:"
                + str(row.observation_id),
            },
            reason_code="MISSING_VALID_EVIDENCE"
            if result == "UNKNOWN"
            else "CRITERION_SATISFIED"
            if result.endswith(("MATCH", "PASS"))
            else "CRITERION_NOT_SATISFIED",
            explanation="fixture",
        )
        for field, attr, result in (
            ("cooking.required", "cooking_allowed", cook),
            ("private_bathroom.required", "private_bathroom", bath),
        )
    )
    return row.model_copy(
        update={
            "screening": row.screening.model_copy(update={"decisions": decisions}),
            "fact_observed_at": datetime(2026, 10, 19, tzinfo=UTC),
        }
    )


def inventory(*rows):
    return ListingSearchResult(
        rule_set_version="m05-search-v1", total=len(rows), listings=rows
    )


def test_changing_only_importance_changes_order_within_same_evidence_group():
    a, b = candidate(), candidate("SOFT_MISS", "SOFT_MATCH")
    result = inventory(a, b)
    original = result.model_dump_json()
    first = rank_search_result(preferences(), result)
    second = rank_search_result(preferences("nice_to_have", "primary"), result)
    assert first.listings[0].listing_id == a.listing_id
    assert second.listings[0].listing_id == b.listing_id
    assert all(r.advisor_group == "alternative" for r in first.listings)
    assert result.model_dump_json() == original


def test_unknown_has_no_positive_utility_and_never_becomes_satisfied():
    ranked = rank_search_result(
        preferences(), inventory(candidate("UNKNOWN", "UNKNOWN"))
    )
    row = ranked.listings[0]
    assert row.advisor_group == "pending"
    assert row.deterministic_score == Decimal(0)
    assert all(r.result == "unknown" for r in row.advisor_evaluation.criteria)
    assert row.score_version == SCORE_VERSION


def test_hard_failure_excludes_before_any_high_importance_reward():
    result = rank_search_result(
        preferences(hard=True), inventory(candidate("HARD_PASS", "HARD_FAIL"))
    )
    assert not result.listings


def test_evidence_groups_precede_utility_and_repeated_order_is_stable():
    a, b, c = (
        candidate("UNKNOWN", "SOFT_MATCH"),
        candidate(),
        candidate("SOFT_MATCH", "SOFT_MATCH"),
    )
    result = inventory(a, b, c)
    first = rank_search_result(preferences(), result)
    second = rank_search_result(
        preferences(), result.model_copy(update={"listings": (c, a, b)})
    )
    assert [r.advisor_group for r in first.listings] == [
        "primary",
        "alternative",
        "pending",
    ]
    assert [r.listing_id for r in first.listings] == [
        r.listing_id for r in second.listings
    ]
    assert all(
        ordinal_utility(r.advisor_evaluation) == r.deterministic_score
        for r in first.listings
    )


def test_two_explicit_competing_primary_goals_require_a_useful_tradeoff():
    from api.domain.advisor_ranking import conflicting_primary_goals

    state = preferences("primary", "primary")
    state.values = tuple(
        v.model_copy(update={"importance_evidence_text": "做饭和独卫都最重要"})
        for v in state.values
    )
    result = rank_search_result(
        state, inventory(candidate(), candidate("SOFT_MISS", "SOFT_MATCH"))
    )
    goals = conflicting_primary_goals(state, result)
    assert goals is not None and {g.value for g in goals} == {
        "cooking.required",
        "private_bathroom.required",
    }
    agreeing = rank_search_result(
        state, inventory(candidate("SOFT_MATCH", "SOFT_MATCH"))
    )
    assert conflicting_primary_goals(state, agreeing) is None


def test_no_positive_reward_from_duplicate_rule_with_unknown_evidence():
    row = candidate("SOFT_MATCH", "SOFT_MATCH")
    duplicate = row.screening.decisions[0].model_copy(update={"status": "UNKNOWN"})
    row = row.model_copy(
        update={
            "screening": row.screening.model_copy(
                update={"decisions": (*row.screening.decisions, duplicate)}
            )
        }
    )
    ranked = rank_search_result(preferences(), inventory(row)).listings[0]
    assert ranked.deterministic_score == 1
    assert ranked.advisor_group == "pending"


def test_explicit_price_priority_orders_known_same_group_prices_without_rewarding_unknown():
    from api.domain.preferences import PreferenceValue
    from api.domain.rental_candidate_evidence import CandidateEvidence

    state = preferences()
    state.values += (
        PreferenceValue(
            field="priority",
            value="price",
            strength="soft",
            source_message_id="price-turn",
            evidence_text="价格优先",
        ),
    )
    cheap = candidate("SOFT_MATCH", "SOFT_MATCH").model_copy(
        update={
            "monthly_rent_sgd": Decimal(1000),
            "advisor_evidence": CandidateEvidence(monthly_status="verified"),
        }
    )
    costly = candidate("SOFT_MATCH", "SOFT_MATCH").model_copy(
        update={
            "monthly_rent_sgd": Decimal(1500),
            "advisor_evidence": CandidateEvidence(monthly_status="verified"),
        }
    )
    result = rank_search_result(state, inventory(costly, cheap))
    assert result.listings[0].listing_id == cheap.listing_id
    assert result.listings[0].ranking_components[0].quality == 3
    assert result.listings[1].ranking_components[0].quality == 1
    unknown = costly.model_copy(
        update={"advisor_evidence": CandidateEvidence(monthly_status="unknown")}
    )
    result = rank_search_result(state, inventory(unknown))
    assert not result.listings[0].ranking_components


def test_importance_only_update_preserves_prior_value_proof_and_revision():
    from test_advisor_foundation import patch

    from api.domain.preferences import PreferenceField as F

    state = patch(PreferenceState(), F.BUDGET_MAX_MONTHLY_SGD, 1500, "最多1500")
    updated = patch(
        state, F.BUDGET_MAX_MONTHLY_SGD, 1500, "价格最重要", importance="primary"
    )
    old, new = state.values[0], updated.values[0]
    assert new.value == old.value and new.strength == old.strength
    assert new.source_message_id == old.source_message_id
    assert new.evidence_text == old.evidence_text
    assert new.evidence_span == old.evidence_span
    assert new.task_revision == old.task_revision
    assert new.importance_source_message_id == "t2"
    assert new.importance_evidence_text == "价格最重要"


def test_importance_is_applied_before_the_fifty_candidate_page_not_only_after_it():
    from datetime import timedelta
    from types import SimpleNamespace

    from api.domain.rental_candidate_evidence import CandidateEvidence
    from api.domain.screening import SoftSummary
    from api.domain.search import ListingSearchRequest
    from api.services.rental_candidate_evidence import advisor_rank_key

    rows = []
    for index in range(60):
        source = candidate(
            "SOFT_MATCH" if index == 59 else "SOFT_MISS",
            "SOFT_MISS" if index == 59 else "SOFT_MATCH",
        )
        rows.append(
            SimpleNamespace(
                document=SimpleNamespace(
                    listing_id=source.listing_id,
                    monthly_rent_sgd=1300,
                    source_updated_at=datetime(2026, 10, 19, tzinfo=UTC)
                    - timedelta(seconds=index),
                ),
                screening=source.screening.model_copy(
                    update={"soft_summary": SoftSummary(match_count=1, miss_count=1)}
                ),
                eligibility=CandidateEligibility.ELIGIBLE,
                match_reasons=(),
            )
        )
    request = ListingSearchRequest(
        advisor_policy=True,
        preference_importance={
            "cooking.required": "primary",
            "private_bathroom.required": "nice_to_have",
        },
    )
    ordered = sorted(
        rows,
        key=lambda row: advisor_rank_key(
            row, request, CandidateEvidence(monthly_status="verified")
        ),
    )
    assert ordered[0].document.listing_id == rows[-1].document.listing_id
    request = request.model_copy(
        update={
            "preference_importance": {
                "cooking.required": "nice_to_have",
                "private_bathroom.required": "primary",
            }
        }
    )
    ordered = sorted(
        rows,
        key=lambda row: advisor_rank_key(
            row, request, CandidateEvidence(monthly_status="verified")
        ),
    )
    assert rows[-1].document.listing_id not in {
        row.document.listing_id for row in ordered[:50]
    }


def test_competing_primary_question_has_observed_impact_and_no_redundant_confirmation():
    from api.domain.candidate_dialogue import question_plan
    from api.domain.preferences import PreferenceAcknowledgement, PreferenceValue
    from api.services.rental_advisor import choose_decision

    state = preferences("primary", "primary")
    state.values = tuple(
        v.model_copy(update={"importance_evidence_text": "做饭和独卫都最重要"})
        for v in state.values
    ) + (
        PreferenceValue(
            field="rental_mode",
            value="any",
            strength="soft",
            source_message_id="u",
            evidence_text="整租合租都可以",
        ),
    )
    state.consultation.acknowledgements = tuple(
        PreferenceAcknowledgement(
            field=field, status="flexible", source_message_id="u", evidence_text=quote
        )
        for field, quote in (
            ("location.area", "区域不限"),
            ("budget.max_monthly_sgd", "预算不限"),
        )
    )
    result = rank_search_result(
        state, inventory(candidate(), candidate("SOFT_MISS", "SOFT_MATCH"))
    )
    plan = question_plan(state, "谢谢", result)
    assert plan.questions[0].field.value == "priority"
    assert plan.affected_count == 2
    decision = choose_decision(state, "谢谢", result)
    assert decision.action == "ask" and not decision.candidate_ids
    assert "不会放宽" in decision.questions[0].reason


def test_unrelated_importance_edit_does_not_erase_price_goal_but_explicit_price_weight_wins():
    from api.domain.advisor_ranking import explicit_price_component
    from api.domain.preferences import PreferenceValue
    from api.domain.rental_candidate_evidence import CandidateEvidence

    state = preferences()
    state.values = tuple(
        v.model_copy(
            update={
                "importance_source_message_id": "bath-turn",
                "importance_evidence_text": "独卫有更好",
            }
        )
        if v.field.value == "private_bathroom.required"
        else v
        for v in state.values
    ) + (
        PreferenceValue(
            field="priority",
            value="price",
            strength="soft",
            source_message_id="price-turn",
            evidence_text="价格优先",
        ),
    )
    row = candidate().model_copy(
        update={"advisor_evidence": CandidateEvidence(monthly_status="verified")}
    )
    assert explicit_price_component(state, row, (row,)).weight == 3
    state.values += (
        PreferenceValue(
            field="budget.max_monthly_sgd",
            value=1500,
            strength="hard",
            importance="important",
            importance_source_message_id="new-order",
            importance_evidence_text="价格其次",
            source_message_id="budget",
            evidence_text="最多1500",
        ),
    )
    component = explicit_price_component(state, row, (row,))
    assert component.weight == 2 and "new-order" in component.importance_evidence_ref
