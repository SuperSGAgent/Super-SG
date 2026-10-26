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
    CommuteRecurringSchedule,
    CommuteTimeWindow,
    DateRange,
    PreferenceField,
    RentalProfile,
)

FIELDS = {
    "ranking_priority": "priority",
    "budget_ceiling_sgd": "budget.max_monthly_sgd",
    "ideal_budget_sgd": "budget.target_monthly_sgd",
    "occupants": "household.occupants",
    "pets": "household.pets",
    "rental_mode": "rental_mode",
    "room_privacy": "rental.privacy",
    "minimum_bedrooms": "bedrooms.minimum",
    "preferred_bedrooms": "bedrooms.preferred",
    "residence_area": "location.area",
    "school": "destination.school",
    "workplace": "destination.workplace",
    "frequent_destination": "destination.frequent",
    "visit_frequency": "commute.frequency",
    "commute_limit_minutes": "commute.max_minutes",
    "commute_mode": "commute.mode",
    "commute_time_semantics": "commute.time_semantics",
    "commute_time_window": "commute.time_window",
    "commute_recurring_schedule": "commute.recurring_schedule",
    "cooking_required": "cooking.required",
    "cooking_minimum": "cooking.required",
    "private_bathroom_required": "private_bathroom.required",
    "utilities_included_required": "utilities_included.required",
    "landlord_cohabitation_accepted": "landlord_resident.accepted",
    "furnishing": "furnishing",
    "property_type": "property.type",
    "mrt_preference": "transit.mrt",
    "amenities_preference": "amenities",
    "lease_term": "lease.term",
    "move_in_month": "move_in.date_range",
    "move_in_date": "move_in.date_range",
    "move_in_window": "move_in.date_range",
}
FieldName = Literal["ranking_priority", "budget_ceiling_sgd", "ideal_budget_sgd", "occupants", "pets",
    "rental_mode", "room_privacy", "minimum_bedrooms", "preferred_bedrooms", "residence_area", "school",
    "workplace", "frequent_destination", "visit_frequency", "commute_limit_minutes",
    "cooking_required", "cooking_minimum", "private_bathroom_required", "utilities_included_required",
    "landlord_cohabitation_accepted", "furnishing", "property_type", "mrt_preference", "amenities_preference",
    "lease_term", "move_in_month", "move_in_date", "move_in_window",
    "commute_mode", "commute_time_semantics", "commute_time_window", "commute_recurring_schedule"]


class RentalNeedArgumentError(ValueError):
    """Action shape/relationship error, not a semantic interpretation of text."""
    def __init__(self, code, path):
        super().__init__(code)
        self.code=code
        self.path=path


class RentalNeedChanges(AgentModel):
    save_only_quote: str | None = Field(default=None, max_length=500, description="Exact current user request to only save / not search now. Never use a cooking/budget/date answer as pause evidence.")
    resume_search_quote: str | None = Field(default=None, max_length=500,
        description="Exact current instruction to restart/resume finding homes. Leave null for ordinary edits, questions or old-ad consultation while paused.")
    response_request_quote: str | None = Field(default=None, max_length=500,
        description="When the user also asks for an explanation or asks you to ask a question after saving, quote that EXACT current clause here. This keeps search paused but reserves a normal response instead of a bare receipt. Omit for save-only updates.")
    recover_source_message_id: str | None = Field(default=None, max_length=128,
        description="Only the supplied owned pending_input source; literal continuation consent required. This does NOT replay any prior patch. In this SAME call supply actual reinterpreted business values from pending_input.message, e.g. move_in_window.approximate for its month part. Empty recovery is rejected.")
    recovery_confirmation_quote: str | None = Field(default=None,max_length=100)
    ranking_priority: Literal["price", "comfort", "commute", "flexible"] | None = Field(default=None,
        description="User preference for comparison/ranking, not a mandatory property filter. Other needs and convenience concerns remain preserved.")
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
    preferred_bedrooms: int | None = Field(default=None, ge=1, le=20, strict=True,
        description="Whole-unit bedroom bonus, always soft. Preserve the separate minimum_bedrooms hard floor. Clear independently when withdrawn.")
    residence_area: str | None = Field(default=None, max_length=240,
        description="Explicit home-area comparison list or restriction, NOT school/workplace or a factual question. Mark comparison/bonus areas soft; preserve the user's literal list.")
    amenities_preference: str | None = Field(default=None, max_length=240,
        description="Literal room amenity preference, e.g. 有窗. Use soft_fields for bonuses. Unknown advertisement evidence is not an absent feature.")
    school: str | None = Field(default=None, max_length=240, description="Chosen school, not a factual question. Copy the current literal place. For a street/postal address copy the WHOLE contiguous address including postal code/label/punctuation; do not prepend the old school. For a campus-only refinement the exact saved SAME-field name plus a space may prefix the current literal detail. No inferred country, translation or canonical address.")
    workplace: str | None = Field(default=None, max_length=240, description="User workplace literal. For a street/postal address copy the WHOLE contiguous user address including postal code/label/punctuation; do not prepend the old workplace or drop postal details. For a named-building-only refinement the exact saved SAME-field name plus a space may prefix the current literal detail. No inferred country, translation or geocoded canonical address.")
    frequent_destination: str | None = Field(default=None, max_length=240, description="User destination literal. Copy the WHOLE contiguous street/postal address including postal code/label/punctuation; do not prepend the old name or omit postal details. For a named-place-only refinement the exact saved SAME-field name plus a space may prefix the current detail. No inferred country, translation or geocoded canonical address.")
    visit_frequency: str | None = Field(default=None, max_length=240)
    commute_limit_minutes: float | None = Field(default=None, gt=0, le=240, strict=True,
        description="User-stated numeric commute limit. Unqualified within/at most/以内/不超过 is a hard ceiling: set commute_is_mandatory=true. Preferably/about/最好/左右 is flexible: false. Never invent minutes from near.")
    commute_is_mandatory: bool | None = Field(default=None, strict=True,
        description="True for an unqualified numeric ceiling (within/at most/以内/不超过), false for qualified preferably/about/最好/左右 goals. Omit to preserve an unchanged strength; never relax a retained hard limit.")
    commute_mode: Literal["public_transport", "walk", "drive", "cycle"] | None = Field(default=None,
        description="Only user-specified travel mode, never the walking segment to MRT. Unsupported drive/cycle remain saved but do not become transit queries.")
    commute_time_semantics: Literal["depart_at", "arrive_by"] | None = Field(default=None,
        description="User-stated departure versus arrival. Unsupported arrival semantics must not be inverted.")
    commute_time_window: CommuteTimeWindow | None = Field(default=None,
        description="Only an explicitly dated, timezone-aware user time/window. Do not turn service dates into renter facts; use commute_recurring_schedule for an undated weekly routine.")
    commute_recurring_schedule: CommuteRecurringSchedule | None = Field(default=None,
        description="Undated recurring local routine: ISO weekdays 1=Monday...7=Sunday, HH:MM, Asia/Singapore. Combine with commute_time_semantics. No fabricated renter calendar date. Only explicit user timing; service dates remain assumptions.")
    cooking_required: bool | None = Field(default=None, strict=True)
    cooking_minimum: Literal["light", "normal"] | None = Field(default=None,
        description="Minimum cooking capability explicitly requested NOW: light=小煮 suffices; normal=regular meals/stir-frying. Submit again when downgraded even if cooking_required stays true. Never infer from cancellation or a hypothetical; current literal quote required. Keeps cooking permission required, not false.")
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
        description="Use declared business parameter names only, never canonical database paths. Every named field MUST also have a value in this same call. Vague concerns without a value go in context_clause_indices. Ceiling and occupant count cannot be soft.")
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

    def to_action(self, message, *, prior_state=None):
        if len(message) > 500 and any(k not in self.evidence_clauses
                for k in FIELDS if getattr(self, k) is not None
                and not (k == "cooking_required" and self.cooking_minimum is not None)):
            raise ValueError("LONG_MESSAGE_REQUIRES_FIELD_EVIDENCE_CLAUSES")
        clauses = source_clauses(message)
        reset_quote = message
        if self.reset_context_clause is not None:
            if self.reset_context_clause >= len(clauses):
                raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
            reset_quote = clauses[self.reset_context_clause]
        if self.reset_search and len(reset_quote) > 500:
            raise ValueError("LONG_RESET_REQUIRES_CONTEXT_CLAUSE")
        if self.commute_is_mandatory and self.commute_limit_minutes is None:
            raise RentalNeedArgumentError("STRICT_COMMUTE_REQUIRES_A_VALUE", "commute_is_mandatory")
        if self.commute_is_mandatory and "commute_limit_minutes" in self.soft_fields:
            raise RentalNeedArgumentError("STRICT_COMMUTE_CONFLICTS_WITH_SOFT", "soft_fields")
        operations = []
        if self.cooking_minimum is not None:
            from api.domain.cooking_need import quoted_cooking_minimum
            if self.cooking_required is False or {"cooking_required", "cooking_minimum", "cooking.required"} & set(self.clear_fields):
                raise RentalNeedArgumentError("COOKING_MINIMUM_REQUIRES_PERMISSION", "cooking_minimum")
            indexes = {self.evidence_clauses[k] for k in ("cooking_minimum", "cooking_required") if k in self.evidence_clauses}
            if len(indexes) > 1:
                raise RentalNeedArgumentError("COOKING_ALIASES_REQUIRE_SAME_EVIDENCE", "cooking_minimum")
            index = next(iter(indexes), None)
            if index is not None and not 0 <= index < len(clauses):
                raise RentalNeedArgumentError("CLAUSE_REFERENCE_OUT_OF_RANGE", "cooking_minimum")
            quote = clauses[index] if index is not None and index < len(clauses) else message
            if quoted_cooking_minimum(quote) != self.cooking_minimum:
                raise RentalNeedArgumentError("COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL", "cooking_minimum")
        present = {k for k in FIELDS if getattr(self, k) is not None}
        clears = {FIELDS.get(str(key), str(key)) for key in self.clear_fields}
        times = {"commute_time_window", "commute_recurring_schedule"} & present
        if len(times) > 1:
            raise ValueError("CHOOSE_DATED_WINDOW_OR_RECURRING_SCHEDULE")
        if times:
            # One user timing representation replaces the other, never silently
            # leaves a stale dated window overriding a newly stated weekly routine.
            other = "commute.time_window" if "commute_recurring_schedule" in times else "commute.recurring_schedule"
            if prior_state and any(v.field.value == other for v in prior_state.values):
                clears.add(other)
        if {FIELDS[k] for k in present} & clears:
            raise ValueError("FIELD_CANNOT_BE_SET_AND_CLEARED")
        if len({"move_in_month", "move_in_date", "move_in_window"} & present) > 1:
            raise ValueError("CHOOSE_MONTH_OR_EXACT_DATE_OR_WINDOW")
        if self.cooking_minimum is not None:
            present.add("cooking_required")
        if not set(self.soft_fields) <= present:
            raise RentalNeedArgumentError("SOFT_FIELDS_REQUIRE_A_VALUE_IN_THIS_DELTA", "soft_fields")
        if {"budget_ceiling_sgd", "occupants"} & set(self.soft_fields):
            raise ValueError("CEILING_AND_CAPACITY_ARE_HARD_BOUNDS")
        for key in [*FIELDS]:
            value = getattr(self, key)
            if value is None or (key == "cooking_required" and self.cooking_minimum is not None):
                continue
            index = self.evidence_clauses.get(key)
            if key == "cooking_minimum":
                value = True
                index = self.evidence_clauses.get(key, self.evidence_clauses.get("cooking_required"))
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
            elif key in {"move_in_window", "commute_time_window", "commute_recurring_schedule"}:
                value = value.model_dump(mode="json", exclude_none=True)
            strength = "soft" if key in {"ideal_budget_sgd", "ranking_priority", "preferred_bedrooms"} or key in self.soft_fields else "hard"
            if key == "cooking_minimum" and "cooking_required" in self.soft_fields:
                strength = "soft"
            if key == "commute_limit_minutes":
                if self.commute_is_mandatory is not None:
                    strength="hard" if self.commute_is_mandatory else "soft"
                elif key in self.soft_fields:
                    strength="soft"
                else:
                    saved=next((v for v in prior_state.values if v.field.value=="commute.max_minutes"),None) if prior_state is not None and not self.reset_search else None
                    strength=saved.strength if saved is not None else "soft"
            operations.append({"f": FIELDS[key], "v": value, "s": strength, "q": quote})
        for field in sorted(clears):
            operations.append({"f": field, "o": "remove", "q": message})
        return UpdatePreferences(tool="preferences.propose", operations=operations, save_only_quote=self.save_only_quote,
            resume_search_quote=self.resume_search_quote,
            response_request_quote=self.response_request_quote,
            recover_source_message_id=self.recover_source_message_id, recovery_confirmation_quote=self.recovery_confirmation_quote,
            note_clauses=self.context_clause_indices, profile=self.profile,
            withdraw_notes=self.withdraw_context_ids,
            withdrawal_quote=message if self.withdraw_context_ids else None,
            reset_search=self.reset_search, reset_quote=reset_quote if self.reset_search else None)


class BusinessUpdate(RentalNeedChanges):
    tool: Literal["preferences.propose"]


from api.domain.conversation_agent import CompareCommutes
from api.domain.journeys import PlanJourney

BusinessCall = Annotated[BusinessUpdate | SearchHomes | ReadHome | LookupPlace | CheckCommute | CompareCommutes | PlanJourney,
                         Field(discriminator="tool")]


class ConversationWireStep(AgentStep):
    """JSON transport exposes the SAME business contract as native functions."""
    calls: tuple[BusinessCall, ...] = Field(default=(), max_length=4)

    def canonical(self, message, *, prior_state=None, pending_input=None):
        return AgentStep(**self.model_dump(exclude={"calls"}), calls=[
            business_action(c, message, prior_state=prior_state, pending_input=pending_input) if isinstance(c, BusinessUpdate) else c for c in self.calls])


LegacyBusinessCall = Annotated[BusinessUpdate | SearchHomes | ReadHome | LookupPlace,
                               Field(discriminator="tool")]


class LegacyConversationWireStep(ConversationWireStep):
    """A release without route admission cannot advertise the route capability."""
    calls: tuple[LegacyBusinessCall, ...] = Field(default=(), max_length=4)


def business_action(changes, message, *, prior_state=None, pending_input=None):
    if changes.recover_source_message_id:
        from datetime import UTC, datetime

        from api.platform.continuation import validate_adoption
        pending = validate_adoption(pending_input, source_id=changes.recover_source_message_id,
            confirmation=changes.recovery_confirmation_quote, message=message,
            revision=prior_state.revision,values=prior_state.model_dump(mode="json")["values"],now=datetime.now(UTC))
        message=pending.message
    return changes.to_action(message,prior_state=prior_state)
