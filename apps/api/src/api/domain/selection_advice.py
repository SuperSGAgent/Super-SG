"""A recommendation is an evidence claim, not a stable sort position."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.domain.preferences import PreferenceField


class AdviceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criterion: PreferenceField
    evidence_ref: str
    fact_revision: str
    preference_evidence_ref: str | None = None


class SelectionAdvice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy_version: Literal["renter-selection-v1"] = "renter-selection-v1"
    status: Literal["recommended", "withheld"]
    first_choice_id: UUID | None = None
    alternative_ids: tuple[UUID, ...] = Field(default=(), max_length=2)
    compared_candidate_ids: tuple[UUID, ...] = Field(default=(), max_length=50)
    compared_fact_revisions: dict[str, str] = Field(default_factory=dict)
    reason_code: Literal[
        "SOLE_VERIFIED_OPTION",
        "EXPLICIT_PRIORITY_ADVANTAGE",
        "EQUIVALENT_EVIDENCE",
        "INSUFFICIENT_EVIDENCE",
        "NOT_A_RECOMMENDATION",
    ]
    evidence: tuple[AdviceEvidence, ...] = ()
    scope: Literal["current_retrieved_pool"] = "current_retrieved_pool"
    summary: str

    @model_validator(mode="after")
    def coherent_claim(self):
        ids = (self.first_choice_id, *self.alternative_ids)
        if self.status == "withheld":
            if (
                self.first_choice_id is not None
                or self.alternative_ids
                or self.evidence
            ):
                raise ValueError("withheld advice cannot imply a winner or backups")
        elif (
            self.first_choice_id is None
            or not self.evidence
            or len(set(ids)) != len(ids)
            or any(i not in self.compared_candidate_ids for i in ids)
        ):
            raise ValueError(
                "recommended advice requires distinct compared IDs and evidence"
            )
        return self


def selection_advice(*, action, result, displayed_ids) -> SelectionAdvice:
    """Never compare hidden rows away or turn a freshness/UUID tie into fit."""
    rows = tuple(result.listings[:50])
    compared = tuple(r.listing_id for r in rows)
    revisions = {str(r.listing_id): str(r.observation_id) for r in rows}

    def withheld(code, text):
        return SelectionAdvice(
            status="withheld",
            reason_code=code,
            compared_candidate_ids=compared,
            compared_fact_revisions=revisions,
            summary=text + " 仅针对本轮检索范围；最终由你决定，也可以暂不选择。",
        )

    if action != "recommend":
        return withheld(
            "NOT_A_RECOMMENDATION",
            "目前不指定首选；初步浏览、需求待确认或待核实候选不等于正式推荐。",
        )
    # A current value tradeoff may deliberately precede a fully within-target
    # reference. The legacy all-pass badge must not silently nominate that
    # cheaper reference against the actual portfolio order.
    displayed = [r for r in rows if r.listing_id in displayed_ids]
    if displayed and displayed[0].advisor_group == 'alternative':
        return withheld('INSUFFICIENT_EVIDENCE',
            '当前先比较有明确取舍的选项；请结合价差和房间条件决定，不把预算内参考自动指定为首选。')
    primary = [
        r
        for r in rows
        if r.advisor_group == "primary" and r.eligibility.value == "eligible"
    ]
    if not primary:
        return withheld(
            "INSUFFICIENT_EVIDENCE", "没有证据充分的主要候选，不强行选出首选。"
        )
    best = primary[0]
    evaluation = best.advisor_evaluation
    active = (
        tuple(c for c in evaluation.criteria if c.result != "not_applicable")
        if evaluation
        else ()
    )
    if (
        best.listing_id not in displayed_ids
        or not active
        or any(
            c.result != "pass"
            or c.freshness != "current"
            or not c.evidence_ref
            or not c.fact_revision
            for c in active
        )
    ):
        return withheld(
            "INSUFFICIENT_EVIDENCE",
            "首位候选的依据还不完整，不把排序位置当作适合你的证据。",
        )
    reason = "SOLE_VERIFIED_OPTION"
    text = "本轮只有这一套主要候选具备已核实的条件，可优先核对；这不证明它优于资料尚未核实的房源。"
    if len(primary) > 1:
        if any(best.deterministic_score <= r.deterministic_score for r in primary[1:]):
            return withheld(
                "EQUIVALENT_EVIDENCE",
                "主要候选没有明确的偏好优势；展示顺序不代表更适合，暂不强选首选。",
            )
        component = next(
            (
                c
                for c in best.ranking_components
                if c.reason_code == "EXPLICIT_PRICE_PRIORITY"
                and c.quality == 3
                and c.preference_evidence_ref
            ),
            None,
        )
        if component is None:
            return withheld(
                "INSUFFICIENT_EVIDENCE",
                "当前分数差缺少可解释的偏好依据，暂不指定首选。",
            )
        reason = "EXPLICIT_PRIORITY_ADVANTAGE"
        text = "在条件已核实的主要候选中，这套符合你明确表达的价格优先取向，且具有可核对的价格排序优势，建议先核对它。"
    backups = tuple(
        r.listing_id
        for r in rows
        if r.listing_id != best.listing_id
        and r.listing_id in displayed_ids
        and r.advisor_group in {"primary", "alternative"}
        and r.eligibility.value == "eligible"
    )[:2]
    evidence = tuple(
        AdviceEvidence(
            criterion=c.criterion,
            evidence_ref=c.evidence_ref,
            fact_revision=c.fact_revision,
        )
        for c in active
    )
    if reason == "EXPLICIT_PRIORITY_ADVANTAGE":
        evidence += (
            AdviceEvidence(
                criterion=component.field,
                evidence_ref=component.evidence_ref,
                fact_revision=str(best.observation_id),
                preference_evidence_ref=component.preference_evidence_ref,
            ),
        )
    return SelectionAdvice(
        status="recommended",
        first_choice_id=best.listing_id,
        alternative_ids=backups,
        compared_candidate_ids=compared,
        compared_fact_revisions=revisions,
        reason_code=reason,
        evidence=evidence,
        summary=text
        + " 仅针对本轮检索范围；请同时核对逐套取舍和待确认事项，最终由你决定，也可以暂不选择。",
    )
