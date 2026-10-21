"""Bounded, deterministic next-question planning over aggregate evidence only."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from decimal import Decimal

from pydantic import Field

from api.domain.advisor_ranking import conflicting_primary_goals
from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceField as F
from api.domain.rental_advisor import (
    AdvisorModel,
    AdvisorQuestion,
    consultation_options,
    english,
)

PLANNER_VERSION = "candidate-question-v3"


class CandidateFacets(AdvisorModel):
    evaluated_count: int = Field(ge=0, le=50)
    groups: dict[str, int]
    # Closed field names -> category/count. Never a listing ID/address/raw value.
    dimensions: dict[str, dict[str, int]]
    criteria: dict[str, dict[str, int]]


class QuestionPlan(AdvisorModel):
    questions: tuple[AdvisorQuestion, ...] = ()
    signature: str
    reason_codes: tuple[str, ...] = ()
    affected_count: int = 0


FACET_FIELDS = {
    F.BUDGET_MAX_MONTHLY_SGD: "monthly_rent_sgd",
    F.HOUSEHOLD_OCCUPANTS: "max_occupants",
    F.BEDROOMS_MINIMUM: "bedrooms",
    F.PRIVATE_BATHROOM_REQUIRED: "private_bathroom",
    F.LANDLORD_RESIDENT_ACCEPTED: "landlord_resident",
    F.COOKING_REQUIRED: "cooking_allowed",
    F.UTILITIES_INCLUDED_REQUIRED: "utilities_included",
}
ROOM_QUESTIONS = {
    F.PRIVATE_BATHROOM_REQUIRED: (
        r"卫生间|浴室|bathroom|ensuite|en-suite",
        "独立卫生间是必须的，还是可以共用？",
        "Is a private bathroom essential, or could you share one?",
    ),
    F.LANDLORD_RESIDENT_ACCEPTED: (
        r"屋主|房东|landlord|owner",
        "你接受与屋主同住吗？",
        "Would you accept living with the landlord?",
    ),
    F.COOKING_REQUIRED: (
        r"做饭|煮饭|cook|厨房|kitchen",
        "需要允许做饭，还是可以不作要求？",
        "Is permission to cook essential or optional?",
    ),
    F.UTILITIES_INCLUDED_REQUIRED: (
        r"水电|网费|utilities|all.inclusive",
        "水电网包含在租金内是必须的，还是可以另计？",
        "Must utilities be included, or could they be charged separately?",
    ),
}


def candidate_facets(result) -> CandidateFacets:
    rows = result.listings[:50]
    dimensions: dict[str, dict[str, int]] = {}
    for field, attribute in FACET_FIELDS.items():
        counts = Counter()
        for row in rows:
            value = getattr(row, attribute)
            if (
                row.field_statuses.get(attribute) != FieldStatus.PRESENT
                or value is None
            ):
                category = "unknown"
            elif isinstance(value, bool):
                category = "yes" if value else "no"
            elif field == F.BUDGET_MAX_MONTHLY_SGD:
                # Broad public price bands, not per-listing prices or values.
                amount = Decimal(value)
                category = (
                    "under_1500"
                    if amount < 1500
                    else "1500_3000"
                    if amount <= 3000
                    else "over_3000"
                )
            else:
                category = (
                    "one" if value == 1 else "two" if value == 2 else "three_plus"
                )
            counts[category] += 1
        dimensions[field.value] = dict(sorted(counts.items()))
    dimensions[F.RENTAL_PRIVACY.value] = dict(
        sorted(
            Counter(
                row.advisor_evidence.privacy if row.advisor_evidence else "unknown"
                for row in rows
            ).items()
        )
    )
    criteria: dict[str, Counter] = {}
    for row in rows:
        for decision in row.screening.decisions:
            # Criterion types/reason codes are backend enums, not source prose.
            field = decision.evidence.field
            criteria.setdefault(field, Counter())[decision.status.value] += 1
    return CandidateFacets(
        evaluated_count=len(rows),
        groups=dict(
            sorted(Counter(row.advisor_group or "pending" for row in rows).items())
        ),
        dimensions=dimensions,
        criteria={
            key: dict(sorted(value.items())) for key, value in sorted(criteria.items())
        },
    )


def question_plan(state, message, result, *, recent_messages=()) -> QuestionPlan:
    options = consultation_options(
        state, message=message, recent_messages=recent_messages
    )
    facets = candidate_facets(result)
    # Exclude revision/time/evidence IDs: a no-op turn must not reset loop control.
    semantic = {
        "values": sorted(
            (v.field.value, v.value, v.strength.value, v.importance.value)
            for v in state.values
        ),
        "acks": sorted(
            (a.field.value, a.status) for a in state.consultation.acknowledgements
        ),
        "ambiguities": sorted(p.field.value for p in state.pending_clarifications),
        "facets": facets.model_dump(mode="json"),
        "planner": PLANNER_VERSION,
    }
    signature = hashlib.sha256(
        json.dumps(semantic, sort_keys=True, default=str).encode()
    ).hexdigest()
    known = {v.field for v in state.values}
    unavailable = known | {a.field for a in state.consultation.acknowledgements}
    if F.POLICY_COOKING in unavailable:
        unavailable.add(F.COOKING_REQUIRED)
    if F.COOKING_REQUIRED in unavailable:
        unavailable.add(F.POLICY_COOKING)
    pending = {p.field for p in state.pending_clarifications}
    choices = list(options.questions)
    context = (
        " ".join(
            m.get("content", "") for m in recent_messages if m.get("role") == "user"
        )
        + " "
        + message
    )
    mode = next((v.value for v in state.values if v.field == F.RENTAL_MODE), None)
    if mode == "shared" and not options.blockers:
        for field, (pattern, zh, en) in ROOM_QUESTIONS.items():
            counts = facets.dimensions[field.value]
            known_categories = {
                key for key, count in counts.items() if key != "unknown" and count
            }
            if (
                field not in unavailable
                and re.search(pattern, context, re.IGNORECASE)
                and len(known_categories) > 1
            ):
                choices.append(
                    AdvisorQuestion(
                        field=field,
                        question=en if english(message) else zh,
                        reason="Available candidates differ on this condition."
                        if english(message)
                        else "当前候选在这项条件上有明确差异，会影响选择。",
                    )
                )
    conflict = (
        conflicting_primary_goals(state, result) if not options.blockers else None
    )
    if conflict is not None:
        labels = {
            F.BUDGET_MAX_MONTHLY_SGD: "预算",
            F.COOKING_REQUIRED: "做饭",
            F.PRIVATE_BATHROOM_REQUIRED: "独立卫生间",
            F.LANDLORD_RESIDENT_ACCEPTED: "屋主同住条件",
            F.LOCATION_AREA: "区域",
            F.UTILITIES_INCLUDED_REQUIRED: "包含水电",
        }
        names = "与".join(labels.get(f, "主要居住条件") for f in conflict)
        choices = [
            AdvisorQuestion(
                field=F.PRIORITY,
                question="Your two explicitly top-priority goals favour different candidates. Which should we preserve first?"
                if english(message)
                else f"{names}都是你明确标为最重要的偏好，但当前候选不能同时满足。你希望先保留哪一项？",
                reason="Verified candidates offer opposing trade-offs; no hard condition is being relaxed."
                if english(message)
                else "已核实候选有相反取舍；这不会放宽你的任何硬条件。",
            )
        ]
    asked = {
        (item.field, item.context_signature)
        for item in state.consultation.question_history
    }
    ranked = []
    for index, question in enumerate(choices):
        if question.field in unavailable and question.field not in pending:
            continue
        if (question.field, signature) in asked:
            continue
        counts = facets.dimensions.get(question.field.value, {})
        known_counts = [
            count for category, count in counts.items() if category != "unknown"
        ]
        split = sum(known_counts) - max(known_counts, default=0)
        # Ordinal versioned score: true ambiguity dominates every inventory shape.
        eligibility_impact = (
            1000
            if question.field in pending
            else 4
            if question.field in options.blockers
            else 1
        )
        ranking_impact = 1 + split
        user_relevance = (
            3
            if question.field in pending
            else 2
            if question.field in options.blockers
            else 1
        )
        answer_cost = (
            2 if question.field in {F.LOCATION_AREA, F.MOVE_IN_DATE_RANGE} else 1
        )
        score = (
            Decimal(eligibility_impact * ranking_impact * user_relevance) / answer_cost
        )
        ranked.append((score, -index, question, sum(known_counts)))
    if not ranked:
        return QuestionPlan(
            signature=signature,
            reason_codes=("QUESTION_CONTEXT_ALREADY_ASKED",) if choices else (),
        )
    _, _, selected, affected = max(ranked, key=lambda item: item[:2])
    if selected.field == F.PRIORITY and conflict is not None:
        affected = sum(
            1
            for row in result.listings[:50]
            if row.advisor_evaluation is not None
            and row.advisor_evaluation.group in {"verified", "soft_tradeoff"}
        )
    return QuestionPlan(
        questions=(selected,),
        signature=signature,
        affected_count=affected,
        reason_codes=(
            "AMBIGUITY_FIRST"
            if selected.field in pending
            else "CANDIDATE_QUESTION_SELECTED",
        ),
    )
