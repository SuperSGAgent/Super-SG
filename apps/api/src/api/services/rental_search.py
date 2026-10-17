from __future__ import annotations

import re

from api.domain.preferences import DateRange, PreferenceField, PreferenceState
from api.domain.screening import CriterionKind, CriterionType, ScreeningCriterion
from api.domain.search import SEARCH_RULE_SET_VERSION, ListingSearchRequest


def search_request_for_preferences(state: PreferenceState) -> ListingSearchRequest:
    criteria: list[ScreeningCriterion] = []
    locations: list[str] = []
    soft_locations: list[str] = []
    rental_mode: str | None = None
    require_media = False

    for item in state.values:
        kind = (
            CriterionKind.HARD if item.strength.value == "hard" else CriterionKind.SOFT
        )
        if item.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:budget",
                    kind=kind,
                    type=CriterionType.MAX_MONTHLY_RENT_SGD,
                    target=item.value,
                )
            )
            if re.search(
                r"含水电|包水电|含水电网|including utilities|all[- ]inclusive",
                item.evidence_text,
                re.IGNORECASE,
            ):
                criteria.append(
                    ScreeningCriterion(
                        criterion_id="preference:budget_utilities",
                        kind=kind,
                        type="budget.includes_utilities",
                        target=True,
                    )
                )
        elif item.field == PreferenceField.BEDROOMS_MINIMUM:
            criteria.append(
                ScreeningCriterion(
                    criterion_id="preference:bedrooms",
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
            deadline = window.latest or window.earliest
            if deadline:
                criteria.append(
                    ScreeningCriterion(
                        criterion_id="preference:move_in",
                        kind=kind,
                        type=CriterionType.LATEST_AVAILABILITY_DATE,
                        target=deadline,
                    )
                )
        elif item.field in {
            PreferenceField.LOCATION_AREA,
            PreferenceField.DESTINATION_SCHOOL,
            PreferenceField.DESTINATION_WORKPLACE,
        }:
            (locations if kind == CriterionKind.HARD else soft_locations).append(
                str(item.value)
            )
        elif item.field == PreferenceField.RENTAL_MODE:
            value = str(item.value)
            if value in {"shared", "whole_unit"}:
                rental_mode = value
        elif item.field == PreferenceField.MEDIA_REQUIRED:
            require_media = item.value is True

    return ListingSearchRequest(
        advisor_policy=True,
        priority=next(
            (str(v.value) for v in state.values if v.field == PreferenceField.PRIORITY),
            None,
        ),
        criteria=tuple(criteria),
        locations=tuple(dict.fromkeys(locations)),
        soft_locations=tuple(dict.fromkeys(soft_locations)),
        rental_mode=rental_mode,
        require_media=require_media,
        limit=50,
        rule_set_version=SEARCH_RULE_SET_VERSION,
    )
