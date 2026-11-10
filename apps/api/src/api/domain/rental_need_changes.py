"""Business-shaped native tool input; mechanical conversion, never text parsing."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Annotated, Literal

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

if TYPE_CHECKING:
    from api.domain.rental_update_obligation import UpdateTarget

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
    "visitors_policy": "policy.visitors",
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
# One registry owns value names, modifiers and their evidence keys. Profile is
# a value argument but not a persisted PreferenceField or soft/clear selector.
FieldName = Literal[*FIELDS]
STRENGTH_FIELDS = {"commute_is_mandatory": "commute_limit_minutes", "lease_is_mandatory": "lease_term"}
VALUE_ARGUMENTS = (*FIELDS, "profile")
EvidenceFieldName = Literal[*VALUE_ARGUMENTS, *STRENGTH_FIELDS]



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
    visitors_policy: Literal["required", "not_required", "flexible"] | None = Field(default=None,
        description="Actual renter's visitor need: required=needs visitors permitted; not_required=will not bring visitors; flexible=visitor policy not a requirement. Quote current user's own choice, not an advertisement prohibition. Use evidence_clauses, soft_fields and clear_fields as for other needs.")
    cooking_required: bool | None = Field(default=None, strict=True,
        description="Current renter's cooking NEED, not a property rule: false means renter does not need/will not cook, never property must prohibit cooking. True requires an actual current cooking requirement. Use a context note for behavior not changing a need.")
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
    lease_term: str | None = Field(default=None, max_length=240,
        description="Renter's planned/acceptable lease duration. Use lease_is_mandatory=true only for an explicit strict condition, not merely 可以签一年 or a planned 租一年. Unknown property lease terms are not proof of conflict.")
    lease_is_mandatory: bool | None = Field(default=None, strict=True,
        description="Explicit current mandatory versus flexible lease duration. Omit for unchanged strength. Must not make an acceptable duration into a hard property requirement.")
    move_in_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="YYYY-MM for a calendar month, using supplied Singapore year. Never invent an exact day.")
    move_in_date: date | None = Field(default=None, description="Exact user-stated/relative-calendar day only; otherwise month or note.")
    move_in_window: DateRange | None = Field(default=None,
        description="Explicit desired move-in boundaries: earliest and/or latest ISO dates. Use only stated bounds; by a date means latest only, from a date means earliest only. Replaces the old window, not merge. Do not invent a month start/end for a one-sided bound.")
    soft_fields: tuple[FieldName, ...] = Field(default=(), max_length=20,
        description="Use declared business parameter names only, never canonical database paths. Every named field MUST also have a value in this same call. Vague concerns without a value go in context_clause_indices. Ceiling and occupant count cannot be soft.")
    clear_fields: tuple[FieldName | PreferenceField, ...] = Field(default=(), max_length=20,
        description="Explicitly cancelled fields: business names or exact existing canonical field names. Other saved needs remain.")
    evidence_clauses: dict[EvidenceFieldName, Annotated[int, Field(strict=True, ge=0, le=99)]] = Field(default_factory=dict,
        description="Optional declared value/strength argument -> exact current source clause index. commute_is_mandatory binds commute_limit_minutes, lease_is_mandatory binds lease_term. Value and strength evidence both remain exact current-user text; otherwise bind this whole user message.")
    context_clause_indices: tuple[int, ...] = Field(default=(), max_length=10,
        description="Retain unverified concerns such as quiet/night shifts using exact current clause indexes, not paraphrases.")
    withdraw_context_ids: tuple[str, ...] = Field(default=(), max_length=10,
        description="IDs of explicitly withdrawn unverified context notes; never delete history.")
    profile: RentalProfile | None = None
    reset_search: bool = Field(default=False, strict=True,
        description="Only when the user explicitly starts over or clears the old search. Clear current requirements/notes, NEVER history or inventory. Not for questions or ordinary edits.")
    reset_context_clause: int | None = Field(default=None, ge=0, le=99,
        description="Optional exact current clause authorizing reset; required if the whole message exceeds500 characters.")

    def to_action(self, message, *, prior_state=None, actor_context=None, owned_context=None):
        if actor_context is not None:
            from api.domain.renter_actor import (
                bind_renter_actor_context,
                validate_renter_actor_context,
            )
            validate_renter_actor_context(actor_context, owned_context=owned_context, message=message)
            if self.reset_search:
                actor_context = bind_renter_actor_context(reports=(message,),
                    current_message=message, owned_context=owned_context)
        evidence = dict(self.evidence_clauses)
        for key in evidence:
            if (key in VALUE_ARGUMENTS and getattr(self, key) is None
                    and not (key == "cooking_required" and self.cooking_minimum is not None)):
                raise RentalNeedArgumentError("EVIDENCE_REQUIRES_A_VALUE_IN_THIS_DELTA", key)
        for modifier, field in STRENGTH_FIELDS.items():
            if modifier not in evidence:
                continue
            if getattr(self, modifier) is None or getattr(self, field) is None:
                raise RentalNeedArgumentError("STRENGTH_EVIDENCE_REQUIRES_ASSOCIATED_VALUE", modifier)
            evidence.setdefault(field, evidence[modifier])
        if len(message) > 500 and any(k not in evidence
                for k in VALUE_ARGUMENTS if getattr(self, k) is not None
                and not (k == "cooking_required" and self.cooking_minimum is not None)):
            raise ValueError("LONG_MESSAGE_REQUIRES_FIELD_EVIDENCE_CLAUSES")
        clauses = source_clauses(message)
        if any(index >= len(clauses) for index in evidence.values()):
            raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
        # Locate literal clauses in order, including repeated clause text.
        spans, cursor = [], 0
        for clause in clauses:
            start = message.index(clause, cursor)
            spans.append((start, start + len(clause)))
            cursor = start + len(clause)

        def field_quote(key, index):
            modifier = next((m for m, field in STRENGTH_FIELDS.items() if field == key), None)
            modifier_index = evidence.get(modifier) if modifier else None
            if index is None:
                return message
            if modifier_index is None or modifier_index == index:
                return clauses[index]
            # Preserve punctuation/intervening literal text; never synthesize
            # a quotation by concatenating independently interpreted clauses.
            low, high = sorted((index, modifier_index))
            return message[spans[low][0]:spans[high][1]]
        if self.profile is not None:
            from api.domain.preferences import grounded_rental_profile
            index = evidence.get("profile")
            quote = field_quote("profile", index)
            # Evaluate the selected clause while retaining full-message ownership
            # scope; clipping a quoted/ad-attributed clause cannot confer authority.
            if not grounded_rental_profile(self.profile, message, quote=quote, span=spans[index] if index is not None else None, actor_context=actor_context):
                raise RentalNeedArgumentError("PROFILE_REQUIRES_CURRENT_LITERAL", "profile")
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
        if self.lease_is_mandatory is not None and self.lease_term is None:
            raise RentalNeedArgumentError("LEASE_STRENGTH_REQUIRES_A_VALUE", "lease_is_mandatory")
        operations = []
        cooking_quote = None
        cooking_is_preference = False
        if self.cooking_minimum is not None or self.cooking_required is not None:
            from api.domain.cooking_need import cooking_requirement_evidence
            if self.cooking_minimum is not None and (self.cooking_required is False or {"cooking_required", "cooking_minimum", "cooking.required"} & set(self.clear_fields)):
                raise RentalNeedArgumentError("COOKING_MINIMUM_REQUIRES_PERMISSION", "cooking_minimum")
            indexes = {self.evidence_clauses[k] for k in ("cooking_minimum", "cooking_required") if k in self.evidence_clauses}
            if len(indexes) > 1:
                raise RentalNeedArgumentError("COOKING_ALIASES_REQUIRE_SAME_EVIDENCE", "cooking_minimum")
            index = next(iter(indexes), None)
            if index is not None and not 0 <= index < len(clauses):
                raise RentalNeedArgumentError("CLAUSE_REFERENCE_OUT_OF_RANGE", "cooking_minimum")
            quote = clauses[index] if index is not None and index < len(clauses) else message
            proofs = cooking_requirement_evidence(quote, report=message, report_start=spans[index][0] if index is not None else 0, actor_context=actor_context)
            required = self.cooking_required if self.cooking_required is not None else True
            if not proofs or {p.required for p in proofs} != {required}:
                key = "cooking_minimum" if self.cooking_minimum is not None else "cooking_required"
                code = "COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL" if self.cooking_minimum is not None else "COOKING_REQUIRED_REQUIRES_CURRENT_LITERAL"
                raise RentalNeedArgumentError(code, key)
            cooking_is_preference = all(p.preference for p in proofs)
            if self.cooking_minimum is not None and {p.minimum for p in proofs} != {self.cooking_minimum}:
                raise RentalNeedArgumentError("COOKING_MINIMUM_REQUIRES_CURRENT_LITERAL", "cooking_minimum")
            # Both Boolean-only and minimum proposals retain the original
            # contiguous actor proof; omitting the subtype grants no shortcut.
            low = min([spans[index][0] if index is not None else 0, *(p.span[0] for p in proofs)])
            high = spans[index][1] if index is not None else len(message)
            cooking_quote = message[low:high]
            if len(cooking_quote) > 500:
                raise RentalNeedArgumentError("COOKING_ACTOR_EVIDENCE_TOO_LONG", "cooking_minimum")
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
            index = evidence.get(key)
            if key == "cooking_minimum":
                value = True
                index = self.evidence_clauses.get(key, self.evidence_clauses.get("cooking_required"))
            if index is not None and (index < 0 or index >= len(clauses)):
                raise ValueError("CLAUSE_REFERENCE_OUT_OF_RANGE")
            quote = cooking_quote if key in {"cooking_minimum", "cooking_required"} else field_quote(key, index)
            if key in {'school', 'workplace', 'frequent_destination'} and index is not None:
                from api.domain.literal_destination_address import (
                    complete_literal_destination_evidence,
                )
                # A lexical comma can split ONE verbatim supplied address.
                # Complete its starting clause only with that same owned
                # atomic postal span; the strict writer/value stays unchanged.
                quote = complete_literal_destination_evidence(message, value, spans[index]) or quote
            if key in {'private_bathroom_required', 'utilities_included_required', 'landlord_cohabitation_accepted'} and index is not None:
                from api.domain.room_requirement_proof import room_requirement_evidence
                # A clause index points at the proposed field predicate, not
                # permission to shed its topic-less modality tail. Retain only
                # dependency-complete original spans; never infer/change value
                # or strength, nor borrow a nonoverlapping sibling predicate.
                low, high = spans[index]
                proofs = [proof for proof in room_requirement_evidence(message, actor_context=actor_context)
                    if proof.field == FIELDS[key] and proof.value is value and proof.operation == 'set'
                    and low <= proof.span[0] < high]
                if proofs:
                    quote = message[min(low, *(proof.span[0] for proof in proofs)):
                        max(high, *(proof.span[1] for proof in proofs))]
            if key == "pets":
                from api.domain.rental_user_choices import project_user_choices
                pet_fact = next((f for f in project_user_choices((message,), actor_context=actor_context) if f.topic == "pets" and f.quote in quote), None)
                if pet_fact is not None and pet_fact.value == "no_pets":
                    value = "none"
                elif str(value).casefold() in {"none", "no", "false", "无", "没有"} or any(f.topic == "pets" and f.value == "no_pets" for f in project_user_choices((str(value),))):
                    raise RentalNeedArgumentError("PETS_REQUIRES_CURRENT_USER_CHOICE", "pets")
            if key == "visitors_policy":
                from api.domain.rental_user_choices import project_user_choices
                fact = next((f for f in project_user_choices((message,), actor_context=actor_context) if f.topic == "visitors" and f.quote in quote), None)
                if fact is None or fact.value != value:
                    raise RentalNeedArgumentError("VISITOR_POLICY_REQUIRES_CURRENT_USER_CHOICE", "visitors_policy")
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
            if key == "cooking_required" and value is True and cooking_is_preference:
                # This syntax only affects strength after owned literal proof.
                # An importance remark does not cancel an existing hard need.
                saved = next((v for v in prior_state.values if v.field == PreferenceField.COOKING_REQUIRED), None) if prior_state and not self.reset_search else None
                strength = saved.strength if saved else "soft"
            if key == "lease_term":
                import re
                # Only the lease clause determines strength, not e.g. a hard
                # budget elsewhere in this same user message.
                lease_clauses = [c for c in clauses if str(value) in c]
                strict = any(re.search(r"(?:必须|只接受|至少|最少|不得少于|\bmust\b|\bat least\b)[^，,。；;]{0,20}(?:租|签|年|个月|month|year)", c, re.IGNORECASE) for c in lease_clauses)
                flexible = any(re.search(r"可以|可接受|都行|都可以|灵活|不强求|\b(?:can|flexible|acceptable|prefer)\b", c, re.IGNORECASE) for c in lease_clauses)
                saved = next((v for v in prior_state.values if v.field == PreferenceField.LEASE_TERM), None) if prior_state and not self.reset_search else None
                if self.lease_is_mandatory is True or strict:
                    strength = "hard"
                elif self.lease_is_mandatory is False or flexible or key in self.soft_fields:
                    strength = "soft"
                else:
                    strength = saved.strength if saved else "soft"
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


def business_action(changes, message, *, prior_state=None, pending_input=None, actor_context=None, owned_context=None):
    if changes.recover_source_message_id:
        from datetime import UTC, datetime

        from api.platform.continuation import validate_adoption
        pending = validate_adoption(pending_input, source_id=changes.recover_source_message_id,
            confirmation=changes.recovery_confirmation_quote, message=message,
            revision=prior_state.revision,values=prior_state.model_dump(mode="json")["values"],now=datetime.now(UTC))
        message=pending.message
    return changes.to_action(message,prior_state=prior_state, actor_context=actor_context, owned_context=owned_context)


@dataclass(frozen=True)
class NeedChangeGroup:
    """Server-produced candidate group; writer validation is still required."""
    key: str
    targets: tuple[UpdateTarget, ...]
    action: UpdatePreferences | None
    issues: tuple[dict, ...] = ()


@dataclass(frozen=True)
class NeedChangesResolution:
    accepted_action: UpdatePreferences | None
    groups: tuple[NeedChangeGroup, ...]
    declared_targets: tuple[UpdateTarget, ...]
    rejected_targets: tuple[UpdateTarget, ...]
    issues: tuple[dict, ...]


_DEPENDENCY_GROUPS = {
    'budget_party': {'budget_ceiling_sgd', 'ideal_budget_sgd', 'occupants'},
    'rental_shape': {'rental_mode', 'room_privacy', 'minimum_bedrooms', 'preferred_bedrooms'},
    'commute': {'school', 'workplace', 'frequent_destination', 'visit_frequency',
        'commute_limit_minutes', 'commute_is_mandatory', 'commute_mode',
        'commute_time_semantics', 'commute_time_window', 'commute_recurring_schedule'},
    'cooking': {'cooking_required', 'cooking_minimum'},
    'lease': {'lease_term', 'lease_is_mandatory'},
    'move_in': {'move_in_month', 'move_in_date', 'move_in_window'},
    'profile': {'profile'},
    'notes': {'context_clause_indices', 'withdraw_context_ids'},
}


def merge_need_change_groups(groups):
    """Lossless mechanical merge, never an alternative UserTask writer.

    Callers can remove writer-rejected groups and merge the remainder without
    adopting any rejected value or issuing additional preference tool calls.
    """
    actions = [group.action for group in groups if group.action is not None and not group.issues]
    if not actions:
        return None
    collections = {'operations', 'acknowledgements', 'notes', 'note_clauses', 'withdraw_notes'}
    merged = actions[0].model_dump(mode='json')
    for action in actions[1:]:
        data = action.model_dump(mode='json')
        for key, value in data.items():
            if key in collections:
                for item in value:
                    if item not in merged[key]:
                        merged[key].append(item)
            elif value not in (None, False):
                if merged[key] not in (None, False) and merged[key] != value:
                    raise ValueError('NEED_GROUP_MERGE_CONFLICT')
                merged[key] = value
    return UpdatePreferences.model_validate(merged)


def resolve_need_changes(changes, message, *, prior_state=None, pending_input=None, actor_context=None, owned_context=None):
    if actor_context is not None:
        from api.domain.renter_actor import validate_renter_actor_context
        validate_renter_actor_context(actor_context, owned_context=owned_context, message=message)
    """Resolve independent typed declaration groups, preserving rejected targets.

    Only v2 uses this adapter. Invalid envelopes, recovery and reset/control
    remain strict. This does not establish writer acceptance or search rights.
    """
    from api.domain.rental_update_obligation import UpdateTarget, action_targets
    declared = action_targets(changes.model_dump(mode='json', exclude_none=True))
    controls = ('save_only_quote', 'resume_search_quote', 'response_request_quote',
        'recover_source_message_id', 'recovery_confirmation_quote', 'reset_search', 'reset_context_clause')
    if any(getattr(changes, key) not in (None, False) for key in controls):
        action = business_action(changes, message, prior_state=prior_state, pending_input=pending_input, actor_context=actor_context, owned_context=owned_context)
        group = NeedChangeGroup('global_control', declared, action)
        return NeedChangesResolution(action, (group,), declared, (), ())
    # A selector referring to no supplied value is a malformed declaration,
    # not permission to silently drop that selector and accept the rest.
    for key in changes.evidence_clauses:
        if key in VALUE_ARGUMENTS and getattr(changes, key) is None and not (
                key == 'cooking_required' and changes.cooking_minimum is not None):
            raise RentalNeedArgumentError('EVIDENCE_REQUIRES_A_VALUE_IN_THIS_DELTA', key)
    payload = changes.model_dump(mode='json', exclude_none=True, exclude_defaults=True)
    def group_key(key):
        return next((name for name, members in _DEPENDENCY_GROUPS.items() if key in members), key)
    grouped = {}
    def bucket(key):
        return grouped.setdefault(group_key(key), {})
    for key, value in payload.items():
        if key not in {'soft_fields', 'clear_fields', 'evidence_clauses'}:
            bucket(key)[key] = value
    for key in changes.soft_fields:
        bucket(key).setdefault('soft_fields', []).append(key)
    for key in changes.clear_fields:
        business = next((name for name, canonical in FIELDS.items() if canonical == str(key)), str(key))
        bucket(business).setdefault('clear_fields', []).append(key)
    for key, index in changes.evidence_clauses.items():
        associated = STRENGTH_FIELDS.get(key, key)
        bucket(associated).setdefault('evidence_clauses', {})[key] = index
    groups = []
    for name, values in grouped.items():
        targets = action_targets(values)
        try:
            action = RentalNeedChanges.model_validate(values).to_action(message, prior_state=prior_state, actor_context=actor_context, owned_context=owned_context)
            action.note_quotes(message)
            groups.append(NeedChangeGroup(name, targets, action))
        except ValueError as exc:
            issue = {'path': getattr(exc, 'path', name),
                'reason': getattr(exc, 'code', None) or str(exc), 'group': name}
            if not targets:
                targets = (UpdateTarget(field='unknown', action='unknown'),)
            groups.append(NeedChangeGroup(name, targets, None, (issue,)))
    groups = tuple(groups)
    declared = tuple(sorted(set(declared) | {target for group in groups for target in group.targets},
        key=lambda target: (target.field, target.action)))
    rejected = tuple(sorted({target for group in groups if group.issues for target in group.targets},
        key=lambda target: (target.field, target.action)))
    return NeedChangesResolution(merge_need_change_groups(groups), groups, declared, rejected,
        tuple(issue for group in groups for issue in group.issues))
