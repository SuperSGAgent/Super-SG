"""Provider-independent consultation contracts. No intent keywords or IO here."""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

from api.commute.answer_contracts import ItineraryReference, RoutePlan, TravelReference
from api.domain.candidate_discovery import ComparisonHistory, DiscoveryHistory
from api.domain.commute_selection import CommuteSelection
from api.domain.journeys import JourneyState, PlanJourney
from api.domain.preferences import (
    PreferenceField,
    PreferenceImportance,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    RentalProfile,
    preference_value_schema,
)
from api.domain.rental_execution_receipts import PreviousExecutionReceipts
from api.domain.rental_owned_goals import OwnedGoalContinuationRef

AGENT_POLICY_VERSION = "conversation-agent-v1"


def source_clauses(message: str) -> tuple[str, ...]:
    """Literal spans only. Splitting punctuation never assigns intent or fields."""
    # Numeric grouping commas belong to the original literal (S$1,500),
    # not to a separate evidence clause. Keep all text and offsets unchanged;
    # this lexical boundary does not extract or authorize a budget value.
    boundaries = r"[，。；;！!？?\n]|(?<!\d),|,(?!\d{3}(?:\D|$))"
    return tuple(s.strip() for s in re.split(boundaries, message) if s.strip())[:100]


def quote_for(item, message):
    if item.c is None:
        return item.q
    clauses = source_clauses(message)
    if item.c >= len(clauses):
        raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
    return clauses[item.c]


class AgentModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContextNote(AgentModel):
    id: str = Field(min_length=1, max_length=64)
    source_message_id: str = Field(min_length=1, max_length=128)
    quote: str = Field(min_length=1, max_length=500)
    status: Literal["unverified", "withdrawn"] = "unverified"


from api.platform.continuation import PendingInput


class ConversationContext(AgentModel):
    version: Literal["conversation-context-v2"] = "conversation-context-v2"
    authority: Literal["user_reports_not_verified_property_facts"] = "user_reports_not_verified_property_facts"
    preferences: PreferenceState
    pending_input: PendingInput | None = None
    pending_goal_refs: tuple[OwnedGoalContinuationRef, ...] = Field(default=(), max_length=8)
    search_paused: bool = False
    epoch_start_turn: int = Field(default=0, ge=0)
    recent_dialogue: tuple[dict[str, str], ...] = Field(default=(), max_length=24)
    notes: tuple[ContextNote, ...] = Field(default=(), max_length=30)
    journey: JourneyState | None = None
    historical_candidate_refs: tuple[dict[str, str], ...] = Field(default=(), max_length=32)
    previous_execution_receipts: PreviousExecutionReceipts | None = None
    comparison_history: tuple[ComparisonHistory, ...] = Field(default=(), max_length=12)
    discovery_history: tuple[DiscoveryHistory, ...] = Field(default=(), max_length=12)


class AgentTurnTrace(AgentModel):
    version: Literal["conversation-agent-v1"] = "conversation-agent-v1"
    context_version: Literal["conversation-context-v2"] = "conversation-context-v2"
    notes: tuple[ContextNote, ...] = ()
    model_calls: int
    tool_calls: int
    tool_attempts: int
    total_tokens: int
    citations: dict[str, dict[str, str]] = Field(default_factory=dict)
    errors: tuple[str, ...] = ()
    final_answer_valid: bool
    review_status: Literal["not_called", "not_required", "unchanged", "revised", "failed"] = "not_called"
    dialogue_intent: str | None = None
    presentation_action: str | None = None
    context_epoch_start_turn: int = Field(default=0, ge=0)
    selected_commute_coverage: dict[str, str] = Field(default_factory=dict)


def operation_schema(schema):
    schema["oneOf"] = [
        {"properties": {"f": {"const": field.value}, "o": {"const": "set"},
                        "v": preference_value_schema(field), "s": {"enum": ["hard", "soft"]}},
         "required": ["f", "v", "s"]} for field in PreferenceField
    ] + [
        {"properties": {"o": {"const": "remove"}, "v": {"type": "null"},
                        "s": {"type": "null"}}, "required": ["o", "f"]},
    ]
    schema["anyOf"] = [{"properties": {"q": {"minLength": 1}}, "required": ["q"]},
                       {"properties": {"c": {"type": "integer"}}, "required": ["c"]}]


class QuotedOperation(AgentModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra=operation_schema)
    f: PreferenceField
    q: str = Field(default="", max_length=500)
    c: int | None = Field(default=None, ge=0, le=99, description="Index of a verbatim current source clause; use instead of paraphrasing q")
    v: Any = None
    s: PreferenceStrength | None = None
    o: Literal["set", "remove"] = "set"
    i: PreferenceImportance | None = None


class QuotedAcknowledgement(AgentModel):
    f: PreferenceField
    q: str = Field(min_length=1, max_length=500)
    c: int | None = Field(default=None, ge=0, le=99)
    status: Literal["flexible", "declined"]


class UpdatePreferences(AgentModel):
    save_only_quote: str | None = Field(default=None, max_length=500, description="Exact current user instruction to save only / pause housing search. A condition answer is NOT pause consent.")
    resume_search_quote: str | None = Field(default=None, max_length=500,
        description="Exact current explicit instruction to resume housing discovery. Ordinary preference answers and old-source questions do not resume a paused search.")
    response_request_quote: str | None = Field(default=None, max_length=500,
        description="Exact current user clause requesting an explanation/question after saving. Preserve search pause but fulfil this response instead of only returning a receipt.")
    recover_source_message_id: str | None = None
    recovery_confirmation_quote: str | None = None
    tool: Literal["preferences.propose"]
    operations: tuple[QuotedOperation, ...] = Field(default=(), max_length=20)
    acknowledgements: tuple[QuotedAcknowledgement, ...] = Field(default=(), max_length=10)
    profile: RentalProfile | None = None
    # Unsupported concerns remain quoted user reports, never property facts.
    notes: tuple[str, ...] = Field(default=(), max_length=10)
    note_clauses: tuple[int, ...] = Field(default=(), max_length=10,
        description="Preferred: indexes of exact current source clauses to retain as unverified user concerns, without paraphrasing notes")
    withdraw_notes: tuple[str, ...] = Field(default=(), max_length=10)
    withdrawal_quote: str | None = Field(default=None, max_length=500)
    reset_search: bool = False
    reset_quote: str | None = Field(default=None, max_length=500)

    def note_quotes(self, message):
        clauses = source_clauses(message)
        if any(i < 0 or i >= len(clauses) for i in self.note_clauses):
            raise ValueError("NOTE_CLAUSE_REFERENCE_OUT_OF_RANGE")
        return (*self.notes, *(clauses[i] for i in self.note_clauses))

    def patch(self, revision: int, message_id: str, message: str = "") -> PreferencePatch:
        return PreferencePatch(base_revision=revision, operations=[
            {"op": o.o, "field": o.f, "value": o.v, "strength": o.s,
             "importance": o.i, "source_message_id": message_id, "evidence_text": quote_for(o, message)}
            for o in self.operations
        ], acknowledgements=[
            {"field": a.f, "status": a.status, "source_message_id": message_id,
             "evidence_text": quote_for(a, message)} for a in self.acknowledgements
        ])


class SearchHomes(AgentModel):
    tool: Literal["listings.search"]
    offset: int = Field(default=0, ge=0, le=100000)


class ReadHome(AgentModel):
    tool: Literal["listings.detail"]
    listing_id: UUID


class LookupPlace(AgentModel):
    tool: Literal["places.lookup"]
    query: str = Field(min_length=1, max_length=120)
    search_queries: tuple[Annotated[str, Field(min_length=1, max_length=120)], ...] = Field(default=(), max_length=2)

    @field_validator("query")
    @classmethod
    def nonempty_place(cls, value):
        value=value.strip()
        if not value:
            raise ValueError("place query must contain a non-whitespace name")
        return value


class CheckCommute(AgentModel):
    tool: Literal["commute.check"]
    listing_id: UUID
    destination: str | None = Field(default=None, min_length=1, max_length=500)


class CompareCommutes(CommuteSelection):
    tool: Literal["commute.compare"]


ToolCall = Annotated[UpdatePreferences | SearchHomes | ReadHome | LookupPlace | CheckCommute | CompareCommutes | PlanJourney,
                     Field(discriminator="tool")]


def step_schema(schema):
    # Cross-field constraints must be visible to the model, not only hidden in
    # a Python validator. This is protocol design, not semantic repair.
    schema["oneOf"] = [
        {"properties": {"action": {"const": "tools"}, "calls": {"minItems": 1},
                        "reply": {"maxLength": 0}, "listing_ids": {"maxItems": 0},
                        "citations": {"maxItems": 0}}, "required": ["action", "calls"]},
        {"properties": {"action": {"const": "answer"}, "calls": {"maxItems": 0},
                        "reply": {"minLength": 1}}, "required": ["action", "reply"]},
    ]


class AgentStep(AgentModel):
    _task_context: Any = PrivateAttr(default=None)
    model_config = ConfigDict(extra="forbid", json_schema_extra=step_schema)
    action: Literal["tools", "answer"]
    calls: tuple[ToolCall, ...] = Field(default=(), max_length=4)
    reply: str = Field(default="", max_length=4000)
    intent: Literal["ask", "advise", "preview", "recommend", "no_suitable_candidates", "update"] = Field(default="advise",
        description="Use update only for an explicitly paused/save-only edit. An answer to a housing clarification continues the existing task; use preview with update and search.")
    # The read tool exposes up to 8 rows; the presentation layer displays 3.
    # A harmless oversize display selection must not abort a valid transaction.
    listing_ids: tuple[UUID, ...] = Field(default=(), max_length=8)
    citations: tuple[str, ...] = Field(default=(), max_length=8,
        description="Only current observation handles such as source-1. NEVER listing UUIDs or URLs. Selected listing provenance is also bound by the server.")
    travel_references: tuple[TravelReference, ...] = Field(default=(), max_length=8)
    itinerary_references: tuple[ItineraryReference, ...] = Field(default=(), max_length=8)
    route_plans: tuple[RoutePlan, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def action_contract(self):
        if self.action == "answer" and (self.calls or not self.reply.strip()):
            raise ValueError("answer requires prose and no tool calls")
        if self.action == "tools" and (not self.calls or self.reply or self.listing_ids or self.citations):
            raise ValueError("tools requires calls, not an unexecuted answer")
        return self


class FinalAnswer(AgentModel):
    reply: str = Field(min_length=1, max_length=4000)
    intent: Literal["ask", "advise", "preview", "recommend", "no_suitable_candidates", "update"] = Field(default="advise",
        description="Use update only for an explicitly paused/save-only edit. An answer to a housing clarification continues the existing task; use preview with update and search.")
    listing_ids: tuple[UUID, ...] = Field(default=(), max_length=8)
    citations: tuple[str, ...] = Field(default=(), max_length=8,
        description="Only current observation handles such as source-1. NEVER listing UUIDs or URLs. Selected listing provenance is also bound by the server.")
    travel_references: tuple[TravelReference, ...] = Field(default=(), max_length=8)
    itinerary_references: tuple[ItineraryReference, ...] = Field(default=(), max_length=8)
    route_plans: tuple[RoutePlan, ...] = Field(default=(), max_length=3)

__all__ = ["ItineraryReference", "RoutePlan", "TravelReference"]
