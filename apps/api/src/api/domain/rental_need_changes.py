"""Business-shaped native tool input; mechanical conversion, never text parsing."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from api.domain.conversation_agent import (
    AgentModel,
    AgentStep,
    CheckCommute,
    LookupPlace,
    ReadHome,
    SearchHomes,
    UpdatePreferences,
    source_clauses,
)
from api.domain.preferences import (
    CommuteTimeWindow,
    DateRange,
    PreferenceField,
    RentalProfile,
)

FIELDS = {
    "budget_ceiling_sgd": "budget.max_monthly_sgd",
    "ideal_budget_sgd": "budget.target_monthly_sgd",
    "occupants": "household.occupants",
    "pets": "household.pets",
    "rental_mode": "rental_mode",
    "room_privacy": "rental.privacy",
    "minimum_bedrooms": "bedrooms.minimum",
    "residence_area": "location.area",
    "school": "destination.school",
    "workplace": "destination.workplace",
    "frequent_destination": "destination.frequent",
    "visit_frequency": "commute.frequency",
    "commute_limit_minutes": "commute.max_minutes",
    "commute_mode": "commute.mode",
    "commute_time_semantics": "commute.time_semantics",
    "commute_time_window": "commute.time_window",
    "cooking_required": "cooking.required",
    "private_bathroom_required": "private_bathroom.required",
    "utilities_included_required": "utilities_included.required",
    "landlord_cohabitation_accepted": "landlord_resident.accepted",
    "furnishing": "furnishing",
    "property_type": "property.type",
    "mrt_preference": "transit.mrt",
    "lease_term": "lease.term",
    "move_in_month": "move_in.date_range",
    "move_in_date": "move_in.date_range",
    "move_in_window": "move_in.date_range",
}
FieldName = Literal["budget_ceiling_sgd", "ideal_budget_sgd", "occupants", "pets",
    "rental_mode", "room_privacy", "minimum_bedrooms", "residence_area", "school",
    "workplace", "frequent_destination", "visit_frequency", "commute_limit_minutes",
    "cooking_required", "private_bathroom_required", "utilities_included_required",
    "landlord_cohabitation_accepted", "furnishing", "property_type", "mrt_preference",
    "lease_term", "move_in_month", "move_in_date", "move_in_window",
    "commute_mode", "commute_time_semantics", "commute_time_window"]


class RentalNeedChanges(AgentModel):
    budget_ceiling_sgd: float | None = Field(default=None, gt=0, le=100000, strict=True,
        description="Explicit hard monthly TOTAL ceiling. Not a hypothetical market question.")
    ideal_budget_sgd: float | None = Field(default=None, gt=0, le=100000, strict=True,
        description="Soft ideal monthly budget, preserving the separate ceiling.")
    occupants: int | None = Field(default=None, ge=1, le=20, strict=True,
        description="Total people actually moving in; record an explicit couple/family count.")
    pets: str | None = Field(default=None, max_length=240, description="Renter's pets, NOT verified property permission.")
    rental_mode: Literal["whole_unit", "shared", "any"] | None = Field(default=None,
        description="Whole unit=整租. Shared=rent a room in a shared unit, not sharing a bedroom.")
    room_privacy: Literal["private_room", "shared_room", "bedspace", "any"] | None = Field(default=None,
        description="ONLY for shared rental mode. Do not set for whole units or from a negated bedspace.")
    minimum_bedrooms: int | None = Field(default=None, ge=1, le=20, strict=True,
        description="Whole-unit bedroom floor, not an exclusive single room.")
    residence_area: str | None = Field(default=None, max_length=240,
        description="Only explicitly chosen home area, NOT school/workplace or a factual question.")
    school: str | None = Field(default=None, max_length=240, description="Chosen school destination, original name. Questioning a different school does not change this.")
    workplace: str | None = Field(default=None, max_length=240)
    frequent_destination: str | None = Field(default=None, max_length=240)
    visit_frequency: str | None = Field(default=None, max_length=240)
    commute_limit_minutes: float | None = Field(default=None, gt=0, le=240, strict=True,
        description="Only a user-stated numeric target. Never invent minutes from 'near'.")
    commute_mode: Literal["public_transport", "walk", "drive", "cycle"] | None = Field(default=None,
        description="Only user-specified travel mode, never the walking segment to MRT. Unsupported drive/cycle remain saved but do not become transit queries.")
    commute_time_semantics: Literal["depart_at", "arrive_by"] | None = Field(default=None,
        description="User-stated departure versus arrival. Unsupported arrival semantics must not be inverted.")
    commute_time_window: CommuteTimeWindow | None = Field(default=None,
        description="Only an explicitly dated, timezone-aware user time/window. Do not turn service reference dates into renter facts; undated shift timing remains a quoted concern.")
    cooking_required: bool | None = Field(default=None, strict=True)
    private_bathroom_required: bool | None = Field(default=None, strict=True,
        description="False cancels; true+soft_fields makes a bonus, true alone is mandatory.")
    utilities_included_required: bool | None = Field(default=None, strict=True,
        description="False when included/not included are both acceptable. Never infer true from a mention.")
    landlord_cohabitation_accepted: bool | None = Field(default=None, strict=True)
    furnishing: str | None = Field(default=None, max_length=240)
    property_type: Literal["condominium", "apartment", "hdb_block", "landed", "other", "any"] | None = None
    mrt_preference: Annotated[str, Field(max_length=240)] | Literal[False] | None = Field(default=None,
        description="Positive MRT preference text ONLY. False explicitly removes any MRT requirement (not required/either is fine); never save cancellation text as a positive filter. clear_fields also supports removal.")
    lease_term: str | None = Field(default=None, max_length=240)
    move_in_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="YYYY-MM for a calendar month, using supplied Singapore year. Never invent an exact day.")
    move_in_date: date | None = Field(default=None, description="Exact user-stated/relative-calendar day only; otherwise month or note.")
    move_in_window: DateRange | None = Field(default=None,
        description="Explicit desired move-in boundaries: earliest and/or latest ISO dates. Use only stated bounds; by a date means latest only, from a date means earliest only. Replaces the old window, not merge. Do not invent a month start/end for a one-sided bound.")
    soft_fields: tuple[FieldName, ...] = Field(default=(), max_length=20,
        description="Only explicitly flexible preferences. Ceiling and occupant count cannot be soft.")
    clear_fields: tuple[FieldName | PreferenceField, ...] = Field(default=(), max_length=20,
        description="Explicitly cancelled fields: business names or exact existing canonical field names. Other saved needs remain.")
    evidence_clauses: dict[FieldName, int] = Field(default_factory=dict,
        description="Optional field->exact current source clause index; otherwise binds this whole user message.")
    context_clause_indices: tuple[int, ...] = Field(default=(), max_length=10,
        description="Retain unverified concerns such as quiet/night shifts using exact current clause indexes, not paraphrases.")
    withdraw_context_ids: tuple[str, ...] = Field(default=(), max_length=10,
        description="IDs of explicitly withdrawn unverified context notes; never delete history.")
    profile: RentalProfile | None = None
    reset_search: bool = Field(default=False, strict=True,
        description="Only when the user explicitly starts over or clears the old search. Clear current requirements/notes, NEVER history or inventory. Not for questions or ordinary edits.")
    reset_context_clause: int | None = Field(default=None, ge=0, le=99,
        description="Optional exact current clause authorizing reset; required if the whole message exceeds500 characters.")

    def to_action(self, message):
        if len(message) > 500 and any(k not in self.evidence_clauses
                for k in FIELDS if getattr(self, k) is not None):
            raise ValueError("LONG_MESSAGE_REQUIRES_FIELD_EVIDENCE_CLAUSES")
        clauses = source_clauses(message)
        reset_quote = message
        if self.reset_context_clause is not None:
            if self.reset_context_clause >= len(clauses):
                raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
            reset_quote = clauses[self.reset_context_clause]
        if self.reset_search and len(reset_quote) > 500:
            raise ValueError("LONG_RESET_REQUIRES_CONTEXT_CLAUSE")
        operations = []
        present = {k for k in FIELDS if getattr(self, k) is not None}
        clears = {FIELDS.get(str(key), str(key)) for key in self.clear_fields}
        if {FIELDS[k] for k in present} & clears:
            raise ValueError("FIELD_CANNOT_BE_SET_AND_CLEARED")
        if len({"move_in_month", "move_in_date", "move_in_window"} & present) > 1:
            raise ValueError("CHOOSE_MONTH_OR_EXACT_DATE_OR_WINDOW")
        if not set(self.soft_fields) <= present:
            raise ValueError("SOFT_FIELDS_REQUIRE_A_VALUE_IN_THIS_DELTA")
        if {"budget_ceiling_sgd", "occupants"} & set(self.soft_fields):
            raise ValueError("CEILING_AND_CAPACITY_ARE_HARD_BOUNDS")
        for key in [*FIELDS]:
            value = getattr(self, key)
            if value is None:
                continue
            index = self.evidence_clauses.get(key)
            if index is not None and (index < 0 or index >= len(clauses)):
                raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
            quote = clauses[index] if index is not None else message
            if key == "mrt_preference" and value is False:
                operations.append({"f": FIELDS[key], "o": "remove", "q": quote})
                continue
            if key == "move_in_month" and value is not None:
                year, month = map(int, value.split('-'))
                value = {"earliest": date(year, month, 1).isoformat(),
                         "latest": date(year, month, calendar.monthrange(year, month)[1]).isoformat()}
            elif key == "move_in_date" and value is not None:
                value = {"earliest": value.isoformat(), "latest": value.isoformat()}
            elif key in {"move_in_window", "commute_time_window"}:
                value = value.model_dump(mode="json", exclude_none=True)
            strength = "soft" if key == "ideal_budget_sgd" or key in self.soft_fields else "hard"
            operations.append({"f": FIELDS[key], "v": value, "s": strength, "q": quote})
        for field in sorted(clears):
            operations.append({"f": field, "o": "remove", "q": message})
        return UpdatePreferences(tool="preferences.propose", operations=operations,
            note_clauses=self.context_clause_indices, profile=self.profile,
            withdraw_notes=self.withdraw_context_ids,
            withdrawal_quote=message if self.withdraw_context_ids else None,
            reset_search=self.reset_search, reset_quote=reset_quote if self.reset_search else None)


class BusinessUpdate(RentalNeedChanges):
    tool: Literal["preferences.propose"]


BusinessCall = Annotated[BusinessUpdate | SearchHomes | ReadHome | LookupPlace | CheckCommute,
                         Field(discriminator="tool")]


class ConversationWireStep(AgentStep):
    """JSON transport exposes the SAME business contract as native functions."""
    calls: tuple[BusinessCall, ...] = Field(default=(), max_length=4)

    def canonical(self, message):
        return AgentStep(**self.model_dump(exclude={"calls"}), calls=[
            c.to_action(message) if isinstance(c, BusinessUpdate) else c for c in self.calls])


LegacyBusinessCall = Annotated[BusinessUpdate | SearchHomes | ReadHome | LookupPlace,
                               Field(discriminator="tool")]


class LegacyConversationWireStep(ConversationWireStep):
    """A release without route admission cannot advertise the route capability."""
    calls: tuple[LegacyBusinessCall, ...] = Field(default=(), max_length=4)
