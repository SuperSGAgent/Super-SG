from __future__ import annotations

import re

from api.domain.preferences import (
    COOKING_ALLOWED_ALIASES,
    DateRange,
    PreferenceField,
    PreferenceState,
    linked_total_budgets,
    redundant_cooking_policy,
    whole_unit_capacity_covers_two,
)
from api.domain.screening import CriterionKind, CriterionType, ScreeningCriterion
from api.domain.search import SEARCH_RULE_SET_VERSION, ListingSearchRequest


def search_request_for_preferences(state: PreferenceState, *, infer_legacy_evidence: bool | None = None) -> ListingSearchRequest:
    if infer_legacy_evidence is None:
        infer_legacy_evidence = state.consultation.policy_version != "conversation-agent-v1"
    criteria: list[ScreeningCriterion] = []
    locations: list[str] = []
    soft_locations: list[str] = []
    destination_anchors: list[str] = []
    rental_mode: str | None = None
    require_media = False

    for item in state.values:
        kind = (
            CriterionKind.HARD if item.strength.value == "hard" else CriterionKind.SOFT
        )
        room_rules = {
            PreferenceField.LANDLORD_RESIDENT_ACCEPTED: "landlord_resident",
            PreferenceField.PRIVATE_BATHROOM_REQUIRED: "private_bathroom",
            PreferenceField.COOKING_REQUIRED: "cooking_allowed",
            PreferenceField.UTILITIES_INCLUDED_REQUIRED: "utilities_included",
            PreferenceField.TWO_OCCUPANTS_REQUIRED: "two_occupants_allowed",
        }
        if item.field == PreferenceField.POLICY_VISITORS and str(item.value).casefold() in {
            "not_required", "flexible", "no_visitors"
        }:
            # A renter's lack of need is not a positive property-permission filter.
            continue
        if item.field == PreferenceField.POLICY_COOKING and str(item.value).strip().casefold() in COOKING_ALLOWED_ALIASES:
            if not redundant_cooking_policy(state):
                criteria.append(ScreeningCriterion(criterion_id="preference:policy.cooking", kind=kind,
                    type="cooking_allowed", target=True))
            continue
        if item.field == PreferenceField.TWO_OCCUPANTS_REQUIRED and any(v.field==PreferenceField.RENTAL_MODE and v.value=="whole_unit" for v in state.values):
            if item.value and not whole_unit_capacity_covers_two(state):
                criteria.append(ScreeningCriterion(criterion_id="preference:two_occupants.required",
                    kind=kind, type=CriterionType.MIN_MAX_OCCUPANTS, target=2))
            continue
        if item.field in room_rules:
            active = (
                not item.value
                if item.field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                else item.value
            )
            if active:
                criteria.append(
                    ScreeningCriterion(
                        criterion_id=f"preference:{item.field.value}",
                        kind=kind,
                        type=room_rules[item.field],
                        target=item.field != PreferenceField.LANDLORD_RESIDENT_ACCEPTED,
                    )
                )
        elif item.field == PreferenceField.TWO_OCCUPANT_BUDGET:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:two_person_budget",
                    kind=kind,
                    type="maximum_two_occupant_monthly_rent_sgd",
                    target=item.value,
                )
            )
        elif item.field == PreferenceField.BUDGET_TARGET_MONTHLY_SGD:
            criteria.append(ScreeningCriterion(
                criterion_id="preference:budget_target", kind=CriterionKind.SOFT,
                type=CriterionType.MAX_MONTHLY_RENT_SGD, target=item.value,
            ))
        elif item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
            if not linked_total_budgets(state):
                criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:budget",
                    kind=kind,
                    type=CriterionType.MAX_MONTHLY_RENT_SGD,
                    target=item.value,
                )
                )
            if infer_legacy_evidence and not any(
                v.field == PreferenceField.UTILITIES_INCLUDED_REQUIRED
                for v in state.values
            ) and re.search(
                r"含水电|包水电|含水电网|including utilities|all[- ]inclusive",
                item.evidence_text,
                re.IGNORECASE,
            ):
                criteria.append(
                    ScreeningCriterion(
                        criterion_id="preference:budget_utilities",
                        kind=kind,
                        type="utilities_included",
                        target=True,
                    )
                )
        elif item.field in {PreferenceField.BEDROOMS_MINIMUM, PreferenceField.BEDROOMS_PREFERRED}:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:bedrooms" if item.field == PreferenceField.BEDROOMS_MINIMUM else "preference:bedrooms.preferred",
                    kind=kind,
                    type=CriterionType.MIN_BEDROOMS,
                    target=item.value,
                )
            )
        elif item.field == PreferenceField.FURNISHING:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:furnishing",
                    kind=kind,
                    type="furnishing_requirement",
                    target=item.value,
                )
            )
        elif item.field in {
            PreferenceField.TRANSIT_MRT,
            PreferenceField.COMMUTE_MAX_MINUTES,
            PreferenceField.LEASE_TERM,
            PreferenceField.RENTAL_PRIVACY,
            PreferenceField.POLICY_PETS,
            PreferenceField.POLICY_COOKING,
            PreferenceField.POLICY_VISITORS,
            PreferenceField.AMENITIES,
        }:
            criteria.append(
                ScreeningCriterion(
                    criterion_id=f"preference:{item.field.value}",
                    kind=kind,
                    type=item.field.value,
                    target=item.value,
                )
            )
        elif item.field == PreferenceField.HOUSEHOLD_OCCUPANTS:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:occupants",
                    kind=kind,
                    type=CriterionType.MIN_MAX_OCCUPANTS,
                    target=item.value,
                )
            )
        elif item.field == PreferenceField.PROPERTY_TYPE:
            value = item.value
            if value != "any":
                criteria.append(
                    ScreeningCriterion(
                        criterion_id="preference:property_type",
                        kind=kind,
                        type=CriterionType.ACCEPTED_PROPERTY_TYPES,
                        target=tuple(value) if isinstance(value, list) else (value,),
                    )
                )
        elif item.field == PreferenceField.MOVE_IN_DATE_RANGE:
            window = DateRange.model_validate(item.value)
            # Renter's earliest move-in is NOT a property availability deadline.
            # Already-vacant homes may be held until later, but this is unknown
            # without a booking/holding agreement. Keep legacy caller semantics.
            deadline = window.latest or (window.earliest if infer_legacy_evidence else None)
            if deadline:
                criteria.append(
                    ScreeningCriterion(
                        criterion_id="preference:move_in",
                        kind=kind,
                        type=CriterionType.LATEST_AVAILABILITY_DATE,
                        target=deadline,
                    )
                )
            if not infer_legacy_evidence and window.earliest:
                criteria.append(ScreeningCriterion(
                    criterion_id="preference:move_in.date_range",
                    kind=kind, type="move_in.date_range",
                    target=window.model_dump(mode="json", exclude_none=True)))
        elif item.field == PreferenceField.LOCATION_AREA:
            from api.domain.location_catalog import residential_alternatives
            (locations if kind == CriterionKind.HARD else soft_locations).extend(
                residential_alternatives(str(item.value))
            )
        elif item.field in {
            PreferenceField.DESTINATION_SCHOOL,
            PreferenceField.DESTINATION_WORKPLACE,
            PreferenceField.DESTINATION_FREQUENT,
        }:
            # A destination is not a residential area or proof of travel time.
            destination_anchors.append(str(item.value))
        elif item.field == PreferenceField.RENTAL_MODE:
            value = str(item.value)
            if value in {"shared", "whole_unit"}:
                rental_mode = value
        elif item.field == PreferenceField.MEDIA_REQUIRED:
            require_media = item.value is True

    return ListingSearchRequest(
        advisor_policy=True,
        preference_importance={v.field: v.importance for v in state.values},
        priority=next(
            (str(v.value) for v in state.values if v.field == PreferenceField.PRIORITY),
            None,
        ),
        criteria=tuple(criteria),
        locations=tuple(dict.fromkeys(locations)),
        soft_locations=tuple(dict.fromkeys(soft_locations)),
        destination_anchors=tuple(dict.fromkeys(destination_anchors)),
        rental_mode=rental_mode,
        require_media=require_media,
        limit=50,
        rule_set_version=SEARCH_RULE_SET_VERSION,
    )
