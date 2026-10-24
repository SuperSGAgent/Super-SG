"""Pure route fact overlay. Only current, caller-fenced evidence enters here."""

from api.commute.comparison import cache_itineraries, compare_itineraries
from api.domain.advisor_ranking import rank_search_result
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceField as F
from api.domain.screening import (
    CriterionDecision,
    CriterionKind,
    DecisionStatus,
    HardOutcome,
    ReasonCode,
    ScreeningEvidence,
    SoftSummary,
)


def apply_route_evidence(state, result, routes, *, estimated=False):
    preference = next(
        (value for value in state.values if value.field == F.COMMUTE_MAX_MINUTES), None
    )
    listings = []
    for listing in result.listings:
        route = routes.get(listing.listing_id)
        if (
            route is None
            or preference is None
            or route.status not in {"available", "unavailable"}
            or (route.status == "available" and route.total_seconds is None)
        ):
            listings.append(listing)
            continue
        comparison = compare_itineraries(cache_itineraries(route)) if estimated else None
        estimate_minutes = comparison["median_minutes"] if comparison else None
        duration = estimate_minutes * 60 if estimate_minutes is not None else route.total_seconds
        passed = route.status == "available" and duration <= float(preference.value) * 60
        hard = preference.strength.value == "hard"
        status = (
            (DecisionStatus.HARD_PASS if passed else DecisionStatus.HARD_FAIL)
            if hard
            else (DecisionStatus.SOFT_MATCH if passed else DecisionStatus.SOFT_MISS)
        )
        reference_only = bool((getattr(route, "evidence", None) or {}).get("destination_reference", {}).get("assumed"))
        if reference_only or (estimated and hard):
            # One assumed departure is not proof of an all-scenarios hard limit.
            status = DecisionStatus.UNKNOWN
        decision = CriterionDecision(
            criterion_id=f"preference:{F.COMMUTE_MAX_MINUTES.value}",
            kind=CriterionKind.HARD if hard else CriterionKind.SOFT,
            type=F.COMMUTE_MAX_MINUTES.value,
            operator="LESS_THAN_OR_EQUAL",
            target=preference.value,
            status=status,
            rule_id="advisor.route-estimate.v1" if estimated else "advisor.route-threshold.v1",
            rule_set_version=result.rule_set_version,
            listing_id=listing.listing_id,
            observation_id=listing.observation_id,
            evidence=ScreeningEvidence(
                field=F.COMMUTE_MAX_MINUTES.value,
                normalized_value=duration / 60
                if route.total_seconds is not None
                else "no_route",
                field_status=FieldStatus.PRESENT,
                normalization_provenance_reference=f"private-route:{route.id}",
            ),
            reason_code=(ReasonCode.MISSING_VALID_EVIDENCE if status == DecisionStatus.UNKNOWN
                         else ReasonCode.SATISFIED if passed else ReasonCode.NOT_SATISFIED),
            explanation=(
                "路线仅到区域默认MRT参考点，实际公司或学校门口通勤尚未核实。"
                if reference_only else
                f"本次{comparison['option_count']}个可用方案的{'中位数' if comparison['option_count'] > 1 else '单方案参考'}约{duration / 60:.1f}分钟；{'估算在' if passed else '估算超出'}期望上限，不代表每次出行或硬条件已核实。"
                if estimated and route.total_seconds is not None
                else
                f"按明确出发时刻和交通方式查询，通勤{route.total_seconds / 60:.1f}分钟；{'符合' if passed else '超出'}期望上限。"
                if route.total_seconds is not None
                else "在明确时刻、方式和步行换乘约束下无可用路线，不代表其他时刻无路线。"
            ),
        )
        decisions = tuple(
            d
            for d in listing.screening.decisions
            if d.criterion_id != decision.criterion_id
        ) + (decision,)
        hard_statuses = [d.status for d in decisions if d.kind == CriterionKind.HARD]
        outcome = (
            HardOutcome.HARD_FAIL
            if DecisionStatus.HARD_FAIL in hard_statuses
            else HardOutcome.UNKNOWN
            if any(
                s in {DecisionStatus.UNKNOWN, DecisionStatus.UNSUPPORTED}
                for s in hard_statuses
            )
            else HardOutcome.HARD_PASS
            if hard_statuses
            else HardOutcome.NO_HARD_CRITERIA
        )
        soft_statuses = [d.status for d in decisions if d.kind == CriterionKind.SOFT]
        screening = listing.screening.model_copy(
            update={
                "decisions": decisions,
                "overall_hard_outcome": outcome.value,
                "soft_summary": SoftSummary(
                    match_count=soft_statuses.count(DecisionStatus.SOFT_MATCH),
                    miss_count=soft_statuses.count(DecisionStatus.SOFT_MISS),
                    unknown_count=soft_statuses.count(DecisionStatus.UNKNOWN),
                    unsupported_count=soft_statuses.count(DecisionStatus.UNSUPPORTED),
                ).model_dump(),
            }
        )
        listings.append(
            listing.model_copy(
                update={
                    "screening": screening,
                    "missing_fields": tuple(
                        field
                        for field in listing.missing_fields
                        if reference_only or (estimated and hard) or field not in {"commute", F.COMMUTE_MAX_MINUTES.value}
                    ),
                }
            )
        )
    return rank_search_result(
        state, result.model_copy(update={"listings": tuple(listings)})
    )
