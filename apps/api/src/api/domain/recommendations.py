from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.domain.rental_advisor import AdvisorDecision
from api.domain.search import ListingSearchResult, SearchListing
from api.domain.selection_advice import SelectionAdvice


class RecommendationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecommendationStatus(StrEnum):
    RESULTS = "results"
    NO_RESULTS = "no_results"
    AMBIGUOUS = "ambiguous"


class RecommendationCandidate(RecommendationModel):
    listing: SearchListing
    category: str = Field(pattern="^(confirmed_match|needs_confirmation)$")
    satisfied: tuple[str, ...] = ()
    tradeoffs: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    route_evidence_id: UUID | None = None
    route_queried_at: datetime | None = None
    why_suitable: str | None = None
    next_verification: str | None = None


class RecommendationQuestion(RecommendationModel):
    field: str
    question: str
    reason: str
    affected_candidate_count: int = Field(ge=0)


class RelaxationProposal(RecommendationModel):
    proposal_id: str
    field: str
    label: str
    current_value: str | None = None
    proposed_value: str
    explanation: str
    acceptance_message: str


class RecommendationBinding(RecommendationModel):
    assessment_policy_version: str | None = None
    assessment_context_identity: str | None = None
    candidate_assessment_revisions: dict[str, str] = Field(default_factory=dict)
    feedback_revision: int = Field(default=0, ge=0)
    snapshot_id: UUID
    task_id: UUID
    workflow_run_id: UUID
    preference_revision: int = Field(ge=0)
    catalog_revision: str
    rule_set_version: str
    score_version: str
    observation_ids: tuple[UUID, ...]
    generated_at: datetime
    ranking_policy_version: str | None = None
    owner_scope: str | None = None
    listing_fact_revisions: dict[str, str] = Field(default_factory=dict)
    route_evidence_revisions: dict[str, str] = Field(default_factory=dict)
    context_current: bool | None = None
    route_context_id: UUID | None = None
    route_policy_version: str | None = None
    origin_geo_revisions: dict[str, str] = Field(default_factory=dict)
    poi_evidence_revisions: dict[str, str] = Field(default_factory=dict)
    expires_at: AwareDatetime | None = None


class RecommendationExperience(RecommendationModel):
    selection_advice: SelectionAdvice | None = None
    status: RecommendationStatus
    binding: RecommendationBinding
    search_result: ListingSearchResult
    confirmed_matches: tuple[RecommendationCandidate, ...] = ()
    needs_confirmation: tuple[RecommendationCandidate, ...] = ()
    high_impact_disclosures: tuple[str, ...] = ()
    relaxation_proposals: tuple[RelaxationProposal, ...] = ()
    next_question: RecommendationQuestion | None = None
    summary_text: str
    advisor: AdvisorDecision | None = None
    alternatives: tuple[RecommendationCandidate, ...] = ()
    preview: tuple[RecommendationCandidate, ...] = ()

    @property
    def candidate_count(self) -> int:
        return (
            len(self.confirmed_matches)
            + len(self.needs_confirmation)
            + len(self.alternatives)
            + len(self.preview)
        )

    def json_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
