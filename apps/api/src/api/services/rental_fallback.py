from __future__ import annotations

import re
from dataclasses import dataclass

from api.domain.furnishing import furnishing_literal
from api.domain.preference_reconciliation import reconcile_patch
from api.domain.preferences import (
    PreferenceAcknowledgement,
    PreferenceClarification,
    PreferenceField,
    PreferenceImportance,
    PreferenceOperation,
    PreferencePatch,
    PreferenceState,
    PreferenceStrength,
    RentalProfile,
    explicit_strength,
    requirement_clause,
    room_requirement_literal,
)
from api.domain.rental_language import (
    DURATION,
    SHARED_ROOM,
    commute_minutes,
    household_counts,
    lease_literal,
)
from api.domain.requirement_semantics import (
    approximate_date,
    bedroom_minimum_literal,
    budget_target_literal,
    entity_pattern,
    flexible_residence,
    frequency_literal,
    household_pet_literal,
    is_place_location_query,
    non_residential_reference,
    normalize_public_alternatives,
    normalized_frequency,
    private_bedroom_not_unit_size,
    relative_calendar_month,
    requirement_clauses,
    station_reference_not_requirement,
    workplace_literal,
)
from api.services.search import (
    AMBIGUOUS_LOCATION_TERMS,
    AREA_CATALOG,
    resolve_search_locations,
)


@dataclass(frozen=True)
class EvidenceOnlyPreferenceFallback:
    """A bounded fallback for invalid structured model output.

    The fallback only accepts literal, locally validated signals. It never invents
    listing facts and never retries the provider, so the per-turn model-call budget
    remains unchanged.
    """

    reply: str
    patch: PreferencePatch
    profile: RentalProfile | None
    ready: bool


_SCHOOL = re.compile(
    r"(?<![A-Za-z0-9])(NUS|NTU|SMU|SUTD|SIT|SUSS)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_PRICE_PRIORITY = re.compile(
    r"比较便宜|便宜(?:一点|一些|些)?|价格优先|低价|最便宜|"
    r"affordable|cheaper|cheap(?:est)?|lowest\s+price|budget[- ]friendly",
    re.IGNORECASE,
)
_BUDGET = re.compile(
    r"(?:预算|最多|上限|不超过|不能超过|max(?:imum)?|budget)\s*(?:改成|改为|改到|调整为|更新为|是|为|约|大概|至少|最低|around|of|minimum|at least)?\s*"
    r"(?:SGD|S\$|\$)?\s*([0-9]{3,6})(?![0-9])(?:\s*(?:新币|元|sgd))?(?:\s*(?:左右|上下))?",
    re.IGNORECASE,
)
_SHARED = re.compile(
    SHARED_ROOM.pattern + r"|租独立(?:房间|卧室|普通房)", re.IGNORECASE
)
_WHOLE_UNIT = re.compile(
    r"整租|整套|whole\s+unit|entire\s+(?:unit|home)", re.IGNORECASE
)
_STUDENT = re.compile(
    r"我是.{0,12}(?:学生|留学生)|I(?:'m| am).{0,12}student", re.IGNORECASE
)
_LOCATION_FIELDS = {
    PreferenceField.LOCATION_AREA,
    PreferenceField.DESTINATION_SCHOOL,
    PreferenceField.DESTINATION_WORKPLACE,
    PreferenceField.DESTINATION_FREQUENT,
}


_NUMBER = r"(?:[0-9]{1,2}|[一二两三四五六七八九十]{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)"
_HOUSEHOLD = re.compile(
    rf"一家({_NUMBER})口|(?<![A-Za-z0-9])({_NUMBER})\s*(?:个人|人|persons?\b|people\b|occupants\b)|family\s+of\s+({_NUMBER})(?![a-z])",
    re.IGNORECASE,
)
_BEDROOMS = re.compile(
    rf"(?<![A-Za-z0-9])({_NUMBER})\s*(?:间卧室|卧室|卧|居室|房(?!式)|[- ]?bedrooms?\b)",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"不要|不想|不住|不考虑|排除|不是|不需要|取消|不再|\b(?:not|don't|avoid|exclude|cancel)\b",
    re.IGNORECASE,
)
_ALTERNATIVE = re.compile(r"或者|还是|或|\bor\b|可能|也许|maybe", re.IGNORECASE)
_HARD_CAP = re.compile(
    r"最多|上限|不超过|不能超过|必须|至多|maximum|\bmax\b|at most|no more than",
    re.IGNORECASE,
)
_BUDGET_AMBIGUOUS = re.compile(
    r"取消|不要|不限|无所谓|至少|最低|以上|minimum|at least|或者|或|\bor\b|[0-9]\s*(?:到|至|[-~～])\s*[0-9]|[0-9]\s*[kK]|[0-9]\.[0-9]",
    re.IGNORECASE,
)
_COUNT_RANGE = re.compile(
    rf"最多|至多|不超过|at most|at least|between|({_NUMBER})\s*(?:到|至|[-~～])\s*({_NUMBER})",
    re.IGNORECASE,
)


def _count(value: str) -> int | None:
    words = dict(
        zip(
            [
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
                "ten",
            ],
            range(1, 11),
        )
    )
    digits = {char: n for n, char in enumerate("零一二三四五六七八九")}
    digits["两"] = 2
    value = value.lower()
    if value.isdigit():
        result = int(value)
    elif value in words:
        result = words[value]
    elif value in digits:
        result = digits[value]
    elif "十" in value and value.count("十") == 1:
        tens, ones = value.split("十")
        result = (digits.get(tens, 1) if tens else 1) * 10 + (
            digits.get(ones, 0) if ones else 0
        )
    else:
        return None
    return result if 1 <= result <= 20 else None


def _clause(message: str, evidence: str) -> str:
    return requirement_clause(message, evidence)


def _uncertain_clause(message: str, evidence: str) -> bool:
    clause = _clause(message, evidence)
    return bool(_NEGATION.search(clause) or _ALTERNATIVE.search(clause))


def destination_reference_only(state: PreferenceState, message: str, value: str) -> bool:
    """An entity's known destination role is not evidence of a home location."""
    if non_residential_reference(message, value):
        return True
    destinations = {str(item.value).strip().casefold() for item in state.values if item.field in {
        PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_WORKPLACE,
        PreferenceField.DESTINATION_FREQUENT,
    }}
    clause = _clause(message, value)
    travel_context = re.search(r"出行|通勤|目的地|常去|\b(?:destination|commute|commuting)\b", clause, re.IGNORECASE)
    if value.strip().casefold() not in destinations and not travel_context:
        return False
    if any(item.field == PreferenceField.LOCATION_AREA for item in state.pending_clarifications):
        return False
    return not re.search(r"住|租|房|区域|\b(?:live|living|rent|stay|area|neighborhood|neighbourhood)\b", clause, re.IGNORECASE)


def evidence_only_preference_fallback(
    *,
    message: str,
    client_message_id: str,
    state: PreferenceState,
) -> EvidenceOnlyPreferenceFallback:
    operations: list[PreferenceOperation] = []

    school_matches = [m for m in _SCHOOL.finditer(message)
                      if not is_place_location_query(requirement_clause(message, m.group()))]
    schools = {item.group(0).upper() for item in school_matches}
    school = school_matches[0] if len(schools) == 1 else None
    clarifications: list[PreferenceClarification] = []

    def ambiguous(field: PreferenceField, evidence: str) -> None:
        clarifications.append(
            PreferenceClarification(
                field=field,
                source_message_id=client_message_id,
                evidence_text=evidence[:500],
                reason=(
                    "这项条件暂时无法可靠确认，请明确你最终希望采用的条件。"
                    if re.search(r"[\u3400-\u9fff]", message)
                    else "I could not reliably confirm this requirement. Please state the condition you want to use."
                ),
            )
        )

    def accept(
        field: PreferenceField,
        value: object,
        evidence: str,
        strength: PreferenceStrength = PreferenceStrength.HARD,
    ) -> None:
        if field == PreferenceField.COMMUTE_FREQUENCY:
            value = normalized_frequency(str(value)) or value
        operations.append(_set(field, value, strength, client_message_id, evidence))

    def location(field: PreferenceField, value: str, evidence: str) -> None:
        clause = _clause(message, evidence)
        strength, conflict = explicit_strength(
            clause, approximate=field == PreferenceField.COMMUTE_MAX_MINUTES
        )
        affirmed_workplace = field == PreferenceField.DESTINATION_WORKPLACE and workplace_literal(clause) == value
        if conflict or (_uncertain_clause(message, evidence) and not affirmed_workplace):
            ambiguous(field, clause)
        else:
            accept(
                field,
                value,
                clause if strength else evidence,
                strength or PreferenceStrength.HARD,
            )

    # Retain explicit transit requirements even when structured extraction fails.
    # These are requirements only, never verified distance or route facts.
    for field, marker in (
        (PreferenceField.TRANSIT_MRT, r"(?<![A-Za-z0-9])MRT(?![A-Za-z0-9])|地铁"),
        (PreferenceField.COMMUTE_MAX_MINUTES, r"通勤|单程|\bcommut\w*\b|one.way|(?:地铁|巴士|公交|MRT|bus|train).{0,15}(?:到|去).{0,20}(?:分钟|minutes?)|(?:bus|train|MRT).{0,25}(?:ride|trip|journey).{0,25}(?:minutes?|hours?)"),
    ):
        clauses = [
            part.strip()
            for part in requirement_clauses(message)
            if re.search(marker, part, re.IGNORECASE)
        ]
        if field == PreferenceField.TRANSIT_MRT:
            clauses = [c for c in clauses if not re.search(r"噪音|吵|noise|noisy", c, re.IGNORECASE)
                       or re.search(r"靠近|附近|步行到|走到|\bnear\b|\bclose\b", c, re.IGNORECASE)]
        elif any(DURATION.search(c) for c in clauses):
            # A later 'as long as the commute works' is context, not a second
            # duration proposal conflicting with the explicit one-way limit.
            clauses = [c for c in clauses if DURATION.search(c)]
        if not clauses:
            continue
        clause = clauses[0]
        if field == PreferenceField.TRANSIT_MRT and (station_reference_not_requirement(clause) or (normalize_public_alternatives(clause) != clause and DURATION.search(clause))):
            continue
        if re.search(r"(?:不要|别).{0,8}(?:替我|假设|猜|默认|设置)|do not.{0,8}(?:assume|invent|set)", clause, re.IGNORECASE):
            continue
        strength, conflict = explicit_strength(
            clause, approximate=field == PreferenceField.COMMUTE_MAX_MINUTES
        )
        cancelled = re.search(
            r"取消.{0,12}(?:要求|限制)|不再要求|(?:不需要|没有).{0,12}(?:要求|限制)|(?:remove|cancel).{0,30}(?:requirement|limit)",
            clause,
            re.IGNORECASE,
        )
        if len(clauses) != 1 or conflict or len(clause) > 240:
            ambiguous(field, clause)
        elif cancelled:
            operations.append(
                PreferenceOperation(
                    op="remove",
                    field=field,
                    source_message_id=client_message_id,
                    evidence_text=clause,
                )
            )
        elif (_uncertain_clause(normalize_public_alternatives(clause), normalize_public_alternatives(clause))
              if field == PreferenceField.COMMUTE_MAX_MINUTES else _uncertain_clause(message, clause)):
            ambiguous(field, clause)
        elif field == PreferenceField.TRANSIT_MRT:
            if re.search(r"靠近|附近|近|步行到|走到|\bnear\b|\bclose\b|walk.{0,12}(?:mrt|station)", clause, re.IGNORECASE):
                accept(field, clause, clause, strength or PreferenceStrength.HARD)
            elif re.search(r"噪音|吵|noise|noisy", clause, re.IGNORECASE):
                # Asking about the railway's noise is not a transit preference.
                continue
            elif re.search(r"坐地铁|乘地铁|搭地铁|take.{0,8}(?:MRT|train)|by (?:MRT|train)", clause, re.IGNORECASE):
                # A trip mode is not a request to live near a rail station.
                continue
            else:
                ambiguous(field, clause)
        else:
            limit = commute_minutes(clause)
            if limit is not None:
                if normalize_public_alternatives(clause) != clause:
                    accept(PreferenceField.COMMUTE_MODE, "public_transport", clause, PreferenceStrength.HARD)
                accept(
                    field,
                    limit,
                    clause,
                    strength or PreferenceStrength.HARD,
                )
            else:
                ambiguous(field, clause)

    lease_clauses = [
        part.strip()
        for part in requirement_clauses(message)
        if re.search(
            r"租期|(?:租|lease|rent).*?(?:年|月|year|month)|\b(?:year|month)s?\b.*?\blease\b",
            part,
            re.IGNORECASE,
        )
    ]
    for clause in lease_clauses[:1]:
        strength, conflict = explicit_strength(clause)
        literal = lease_literal(clause)
        if len(lease_clauses) > 1 or len(clause) > 240 or conflict:
            ambiguous(PreferenceField.LEASE_TERM, clause)
        elif re.search(
            r"(?:取消|不再要求)租期(?:要求|限制)?|(?:remove|cancel).{0,12}lease.{0,12}(?:requirement|limit)",
            clause,
            re.IGNORECASE,
        ):
            operations.append(
                PreferenceOperation(
                    op="remove",
                    field=PreferenceField.LEASE_TERM,
                    source_message_id=client_message_id,
                    evidence_text=clause,
                )
            )
        elif _uncertain_clause(message, clause) or literal is None:
            ambiguous(PreferenceField.LEASE_TERM, clause)
        else:
            accept(
                PreferenceField.LEASE_TERM,
                literal,
                clause,
                strength or PreferenceStrength.HARD,
            )

    if school is not None:
        location(
            PreferenceField.DESTINATION_SCHOOL, school.group().upper(), school.group()
        )
    elif len(schools) > 1:
        ambiguous(PreferenceField.DESTINATION_SCHOOL, message)

    frequent_clauses = []
    for clause in requirement_clauses(message):
        workplace = workplace_literal(clause)
        if workplace:
            location(PreferenceField.DESTINATION_WORKPLACE, workplace, workplace)
        frequency = frequency_literal(clause)
        anchored_reference = bool(re.search(r"(?:我|我们).{0,4}(?:去那里|去那边)|\b(?:I|we) go there\b", clause, re.IGNORECASE)) and (
            any(v.field in {PreferenceField.DESTINATION_WORKPLACE, PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_FREQUENT} for v in state.values)
            or any(op.field in _LOCATION_FIELDS - {PreferenceField.LOCATION_AREA} for op in operations)
        )
        if frequency and (workplace or anchored_reference or re.search(r"通勤|上班|工作|办公室|commut|work|office|常去|经常去", clause, re.IGNORECASE)):
            accept(PreferenceField.COMMUTE_FREQUENCY, normalized_frequency(frequency) or frequency, frequency, PreferenceStrength.SOFT)
        match = re.search(
            r"(?:经常去|常去|一般去|通常去|每天去|每周.{0,8}去|frequently visit\s+|often go to\s+)(.+?)(?:上班|工作|学习|读书|通勤|希望|$)",
            clause, re.IGNORECASE,
        )
        if not match:
            continue
        frequent_clauses.append(clause)
        destination = match.group(1).strip()
        if destination and not _SCHOOL.fullmatch(destination):
            if re.search(r"和|以及|或者|或|、|\band\b|\bor\b", destination, re.IGNORECASE):
                ambiguous(PreferenceField.DESTINATION_FREQUENT, clause)
            else:
                location(PreferenceField.DESTINATION_FREQUENT, destination, clause)
        frequency = re.search(r"每天|每日|每周.{0,8}?(?:次|天)|daily|weekly", clause, re.IGNORECASE)
        if frequency:
            accept(PreferenceField.COMMUTE_FREQUENCY, frequency.group(), frequency.group(), PreferenceStrength.SOFT)

    for field in (PreferenceField.DESTINATION_FREQUENT, PreferenceField.COMMUTE_FREQUENCY):
        proposals = [op for op in operations if op.field == field]
        if len(proposals) > 1:
            operations[:] = [op for op in operations if op.field != field]
            if len({op.value for op in proposals}) == 1:
                operations.append(proposals[0])
            else:
                ambiguous(field, message[:500])

    # Catalog matching supplies aliases only. No geocoding, fuzzy locations, or
    # inferred commute facts. Preserve exact source spelling as the evidence.
    areas: dict[str, str] = {}
    for area in AREA_CATALOG:
        if school_matches and area.key == "nus_zone":
            continue
        for alias in area.aliases:
            pattern = re.escape(alias)
            if alias.isascii():
                pattern = entity_pattern(alias)
            match = re.search(pattern, message, re.IGNORECASE)
            if (
                match
                and not any(match.group() in clause for clause in frequent_clauses)
                and not destination_reference_only(state, message, match.group())
                and resolve_search_locations((match.group(),)).status == "resolved"
            ):
                areas[area.key] = match.group()
                break
    if areas:
        evidence = next(iter(areas.values()))
        if len(areas) != 1 or _uncertain_clause(message, evidence):
            ambiguous(PreferenceField.LOCATION_AREA, message)
        else:
            location(PreferenceField.LOCATION_AREA, evidence, evidence)
    elif not school_matches:
        # Preserve an explicit ambiguous region as such; never resolve its centre.
        for region in sorted(AMBIGUOUS_LOCATION_TERMS, key=len, reverse=True):
            pattern = (
                re.escape(region)
                if not region.isascii()
                else entity_pattern(region)
            )
            if match := re.search(pattern, message, re.IGNORECASE):
                if destination_reference_only(state, message, match.group()):
                    continue
                location(PreferenceField.LOCATION_AREA, match.group(), match.group())
                break

    furniture_clauses = [
        part.strip()
        for part in requirement_clauses(message)
        if re.search(r"家具|furnish", part, re.IGNORECASE)
    ]
    if furniture_clauses:
        clause = furniture_clauses[0]
        action, literal = furnishing_literal(clause)
        strength, conflict = explicit_strength(clause)
        if (
            len(furniture_clauses) != 1
            or conflict
            or len(clause) > 500
            or action == "clarify"
        ):
            ambiguous(PreferenceField.FURNISHING, message)
        elif action == "remove":
            operations.append(
                PreferenceOperation(
                    op="remove",
                    field=PreferenceField.FURNISHING,
                    source_message_id=client_message_id,
                    evidence_text=clause,
                )
            )
        elif action == "set":
            accept(
                PreferenceField.FURNISHING,
                literal,
                clause,
                strength or PreferenceStrength.HARD,
            )

    target = budget_target_literal(message)
    if target and 0 < target[0] <= 100_000:
        accept(PreferenceField.BUDGET_TARGET_MONTHLY_SGD, target[0], target[1], PreferenceStrength.SOFT)
    for pet_clause in requirement_clauses(message):
        pet = household_pet_literal(pet_clause)
        if pet:
            accept(PreferenceField.HOUSEHOLD_PETS, pet, pet_clause)
            if pet != "none":
                accept(PreferenceField.POLICY_PETS, pet, pet_clause)
    budgets = list(_BUDGET.finditer(message))
    if budgets:
        budget = budgets[0]
        evidence = budget.group()
        value = float(budget.group(1))
        # Include adjacent range/comparison language when deciding whether the
        # literal is a usable maximum. Do not turn a range/minimum into a cap.
        clause = _clause(message, evidence)
        if len(clause) > 500 or len(budgets) != 1 or _BUDGET_AMBIGUOUS.search(clause):
            ambiguous(PreferenceField.BUDGET_MAX_MONTHLY_SGD, clause)
        elif 0 < value <= 100_000:
            hard = bool(_HARD_CAP.search(clause))
            previous_budget = next(
                (
                    v
                    for v in state.values
                    if v.field == PreferenceField.BUDGET_MAX_MONTHLY_SGD
                ),
                None,
            )
            explicit, _ = explicit_strength(clause, approximate=True)
            hard = hard or (explicit is None and bool(re.search(r"以内|以下", clause)))
            budget_strength = (
                PreferenceStrength.HARD
                if hard
                else explicit
                or (
                    previous_budget.strength
                    if previous_budget
                    else PreferenceStrength.SOFT
                )
            )
            accept(
                PreferenceField.BUDGET_MAX_MONTHLY_SGD,
                value,
                clause,
                budget_strength,
            )
            if re.search(r"两个人.{0,8}(?:总)?预算|两人.{0,8}(?:总)?预算|双人.{0,8}(?:预算|上限)|two.{0,12}(?:total|budget)", clause, re.IGNORECASE):
                accept(PreferenceField.TWO_OCCUPANT_BUDGET, value, clause, budget_strength)
    if (price := _PRICE_PRIORITY.search(message)) and not _uncertain_clause(
        message, price.group()
    ):
        accept(
            PreferenceField.PRIORITY, "price", price.group(), PreferenceStrength.SOFT
        )

    for field, pattern in (
        (PreferenceField.HOUSEHOLD_OCCUPANTS, _HOUSEHOLD),
        (PreferenceField.BEDROOMS_MINIMUM, _BEDROOMS),
    ):
        matches = list(pattern.finditer(message))
        if field == PreferenceField.BEDROOMS_MINIMUM:
            matches = [m for m in matches if not private_bedroom_not_unit_size(_clause(message, m.group()))]
            affirmed = [m for m in matches if not _NEGATION.search(_clause(message, m.group()))]
            if affirmed:
                matches = affirmed
        if (
            field == PreferenceField.BEDROOMS_MINIMUM
            and _SHARED.search(message)
            and not _WHOLE_UNIT.search(message)
        ):
            # Renting one bedroom in a shared flat does not set apartment size.
            matches = [
                m
                for m in matches
                if not re.search(
                    r"\b(?:rent|looking).{0,12}" + re.escape(m.group()),
                    _clause(message, m.group()),
                    re.IGNORECASE,
                )
            ]
        if not matches:
            # Reuse the same people-evidence contract as model validation, not
            # a second narrower list that silently loses explicit solo tenants.
            if field == PreferenceField.HOUSEHOLD_OCCUPANTS:
                counts = household_counts(message)
                clauses = [c.strip() for c in requirement_clauses(message)
                           if household_counts(c)]
                if len(counts) == 1 and clauses and not _uncertain_clause(message, clauses[0]):
                    accept(field, counts.pop(), clauses[0])
            continue
        if field == PreferenceField.BEDROOMS_MINIMUM and len(matches) > 1:
            minimum = bedroom_minimum_literal(message)
            if minimum is not None:
                accept(field, minimum, message[:500])
                continue
        evidence = matches[0].group()
        counts = {
            _count(next(value for value in item.groups() if value)) for item in matches
        }
        clause = _clause(message, evidence)
        if (
            len(counts) != 1
            or None in counts
            or _uncertain_clause(message, evidence)
            # A later price ceiling does not make an earlier literal people or
            # bedroom count a range. Keep range prefixes on that count itself.
            or _COUNT_RANGE.search(clause[:clause.find(evidence) + len(evidence)])
            or (
                field == PreferenceField.BEDROOMS_MINIMUM
                and re.search(r"hdb|组屋", clause, re.IGNORECASE)
                and evidence.endswith("房")
            )
        ):
            ambiguous(field, clause)
        else:
            accept(field, counts.pop(), evidence)

    for clause in requirement_clauses(message):
        types = [
            value
            for pattern, value in (
                (r"(?<![a-z])HDB(?![a-z])|组屋", "hdb_block"),
                (r"(?<![a-z])condo(?:minium)?(?![a-z])|公寓", "condominium"),
                (r"\blanded\b|排屋|独立屋", "landed"),
            )
            if re.search(pattern, clause, re.IGNORECASE)
        ]
        if types and not _NEGATION.search(clause):
            strength, conflict = explicit_strength(clause)
            if not conflict and (
                len(types) == 1
                or re.search(r"都可以|均可|或者|\bor\b|either", clause, re.IGNORECASE)
            ):
                accept(
                    PreferenceField.PROPERTY_TYPE,
                    types if len(types) > 1 else types[0],
                    clause.strip(),
                    strength or PreferenceStrength.HARD,
                )
    type_ops = [op for op in operations if op.field == PreferenceField.PROPERTY_TYPE]
    if len(type_ops) > 1 and re.search(r"也(?:接受|可以|考虑)|亦可|或者|\bor\b|\balso\b", message, re.IGNORECASE):
        operations[:] = [op for op in operations if op.field != PreferenceField.PROPERTY_TYPE]
        if len(message) > 500 or re.search(r"必须|只能|\bmust\b|\bonly\b", message, re.IGNORECASE):
            ambiguous(PreferenceField.PROPERTY_TYPE, message)
        else:
            allowed_types = list(dict.fromkeys(t for op in type_ops for t in (op.value if isinstance(op.value, list) else [op.value])))
            accept(PreferenceField.PROPERTY_TYPE, allowed_types, message,
                   PreferenceStrength.SOFT if any(op.strength == PreferenceStrength.SOFT for op in type_ops) else PreferenceStrength.HARD)
    whole_unit = _WHOLE_UNIT.search(message)
    shared = _SHARED.search(message)
    if shared and re.search(r"不能|不跟|不与|不和|拒绝|不接受|不想|不愿|don't|do not|cannot", _clause(message, shared.group()), re.IGNORECASE):
        shared = None  # Refusing sharing is never evidence for switching to it.
    rental_mode = whole_unit or shared
    if rental_mode:
        if (whole_unit and shared) or _uncertain_clause(message, rental_mode.group()):
            ambiguous(
                PreferenceField.RENTAL_MODE, _clause(message, rental_mode.group())
            )
        else:
            accept(
                PreferenceField.RENTAL_MODE,
                "whole_unit" if whole_unit else "shared",
                rental_mode.group(),
            )

    acknowledgements = []
    for clause in requirement_clauses(message):
        clause = clause.strip()
        month = relative_calendar_month(clause)
        if month and re.search(r"入住|搬入|mov(?:e|ing).?in", clause, re.IGNORECASE):
            accept(PreferenceField.MOVE_IN_DATE_RANGE, month, clause, PreferenceStrength.HARD)
        if approximate_date(clause) and re.search(r"改到|改成|改为|换成|instead|change", clause, re.IGNORECASE) and any(v.field == PreferenceField.MOVE_IN_DATE_RANGE for v in state.values):
            operations.append(PreferenceOperation(op="remove", field=PreferenceField.MOVE_IN_DATE_RANGE, source_message_id=client_message_id, evidence_text=clause))
        for pattern, privacy in (
            (
                r"独享(?:一间)?卧室|独立(?:卧室|房间|普通房)|(?:自己|独自|一个人)住(?:的)?(?:一间)?房间|private (?:bed)?room|own bedroom",
                "private_room",
            ),
            (r"(?:接受|想要|要|找|租)搭房|shared bedroom", "shared_room"),
            (r"(?:要|找|租)床位|bedspace", "bedspace"),
        ):
            if re.search(pattern, clause, re.IGNORECASE) and not re.search(
                r"不要|不想|不是|not |don't", clause, re.IGNORECASE
            ):
                accept(PreferenceField.RENTAL_PRIVACY, privacy, clause)
        for field, marker in (
            (
                PreferenceField.LOCATION_AREA,
                r"区域|地区|(?<!工作)(?<!公司)(?<!通勤)地点|\barea\b|(?<!work )\blocation\b",
            ),
            (PreferenceField.MOVE_IN_DATE_RANGE, r"日期|入住|date|mov(?:e|ing).?in"),
            (PreferenceField.BUDGET_MAX_MONTHLY_SGD, r"预算|budget"),
            (PreferenceField.LEASE_TERM, r"租期|lease"),
            (PreferenceField.DESTINATION_WORKPLACE, r"工作地点|workplace"),
        ):
            if not re.search(marker, clause, re.IGNORECASE):
                continue
            flexible = re.search(
                r"不限|都可以|无所谓|灵活|flexible|any|no preference",
                clause,
                re.IGNORECASE,
            )
            if field == PreferenceField.LOCATION_AREA and flexible_residence(clause):
                flexible = True
            declined = re.search(
                r"暂不|不想(?:提供|说)|不愿|不方便|不提供|不透露|prefer not|rather not",
                clause,
                re.IGNORECASE,
            )
            if not flexible and not declined:
                continue
            acknowledgements.append(
                PreferenceAcknowledgement(
                    field=field,
                    status="flexible" if flexible else "declined",
                    source_message_id=client_message_id,
                    evidence_text=clause,
                )
            )
            if flexible:
                operations = [op for op in operations if op.field != field]
                if any(v.field == field for v in state.values):
                    operations.append(
                        PreferenceOperation(
                            op="remove",
                            field=field,
                            source_message_id=client_message_id,
                            evidence_text=clause,
                        )
                    )
            clarifications = [item for item in clarifications if item.field != field]
    # Literal correction supplies explicit removal evidence in the same atomic patch.
    if (
        any(
            op.field == PreferenceField.RENTAL_MODE and op.value == "shared"
            for op in operations
        )
        and re.search(r"改成|改为|换成|instead|switch", message, re.IGNORECASE)
        and any(v.field == PreferenceField.BEDROOMS_MINIMUM for v in state.values)
    ):
        operations = [
            op for op in operations if op.field != PreferenceField.BEDROOMS_MINIMUM
        ]
        operations.append(
            PreferenceOperation(
                op="remove",
                field=PreferenceField.BEDROOMS_MINIMUM,
                source_message_id=client_message_id,
                evidence_text=message[:500],
            )
        )
    for clause in requirement_clauses(message):
        clause = clause.strip()
        for field in (
            PreferenceField.LANDLORD_RESIDENT_ACCEPTED,
            PreferenceField.PRIVATE_BATHROOM_REQUIRED,
            PreferenceField.UTILITIES_INCLUDED_REQUIRED,
            PreferenceField.COOKING_REQUIRED,
        ):
            literal = room_requirement_literal(field, clause)
            if literal is None:
                if (field == PreferenceField.LANDLORD_RESIDENT_ACCEPTED
                        and re.search(r"房东|屋主|landlord|owner", clause, re.IGNORECASE)
                        and re.search(r"同住|一起住|跟.{0,10}住|live with", clause, re.IGNORECASE)
                        and re.search(r"还没决定|不确定|在考虑|undecided|not sure", clause, re.IGNORECASE)):
                    ambiguous(field, clause)
                continue
            if field == PreferenceField.COOKING_REQUIRED and not re.search(
                r"必须|允许|可以做饭|能做饭|不需要|不要求|不是必须|不必|可选|must|permission|cooking allowed|allowed to cook|optional|not required|don't need",
                clause,
                re.IGNORECASE,
            ):
                continue
            if any(op.field == field for op in operations):
                continue
            strength, conflict = explicit_strength(clause)
            if conflict:
                ambiguous(field, clause)
            else:
                previous = next((v for v in state.values if v.field == field), None)
                if strength is None and re.search(
                    r"最重要|重要|most important|primary|priority",
                    clause,
                    re.IGNORECASE,
                ):
                    strength = (
                        previous.strength
                        if previous and previous.value is literal
                        else PreferenceStrength.SOFT
                    )
                accept(field, literal, clause, strength or PreferenceStrength.HARD)

    # Bounded metadata-only literals reuse an already confirmed value, never
    # invent a new budget/area from a priority phrase or soften its hard cap.
    importance_subjects = {
        PreferenceField.LOCATION_AREA: r"地点|区域|location|area",
        PreferenceField.BUDGET_MAX_MONTHLY_SGD: r"价格|预算|price|budget|rent",
        PreferenceField.FURNISHING: r"家具|furnish",
        PreferenceField.COOKING_REQUIRED: r"做饭|煮饭|cook",
        PreferenceField.PRIVATE_BATHROOM_REQUIRED: r"独卫|独立卫生间|private bathroom",
        PreferenceField.LANDLORD_RESIDENT_ACCEPTED: r"屋主|房东|landlord",
        PreferenceField.LEASE_TERM: r"租期|lease",
        PreferenceField.COMMUTE_MAX_MINUTES: r"通勤|commute",
    }
    for clause in requirement_clauses(message):
        if _ALTERNATIVE.search(clause) or re.search(
            r"不是最重要|不确定|not.*most important", clause, re.IGNORECASE
        ):
            continue
        importance = (
            PreferenceImportance.NICE_TO_HAVE
            if re.search(
                r"有更好|可有可无|不重要|nice.to.have|not important",
                clause,
                re.IGNORECASE,
            )
            else PreferenceImportance.PRIMARY
            if re.search(
                r"最重要|首要|第一优先|most important|top priority",
                clause,
                re.IGNORECASE,
            )
            else PreferenceImportance.IMPORTANT
            if re.search(r"其次|重要|important", clause, re.IGNORECASE)
            else None
        )
        if importance is None:
            continue
        for previous in state.values:
            if previous.field not in importance_subjects or any(
                op.field == previous.field for op in operations
            ):
                continue
            if re.search(importance_subjects[previous.field], clause, re.IGNORECASE):
                operations.append(
                    PreferenceOperation(
                        op="set",
                        field=previous.field,
                        value=previous.value,
                        strength=previous.strength,
                        importance=importance,
                        source_message_id=client_message_id,
                        evidence_text=clause.strip(),
                    )
                )

    profile = RentalProfile.STUDENT if _STUDENT.search(message) else None
    family = re.search(r"一家|家庭|family", message, re.IGNORECASE)
    if family and not _uncertain_clause(message, family.group()):
        profile = RentalProfile.FAMILY
    effective_fields = {item.field for item in state.values}
    effective_fields.update(item.field for item in operations if item.op == "set")
    has_location = bool(effective_fields & _LOCATION_FIELDS)
    ready = (
        not clarifications
        and has_location
        and PreferenceField.BUDGET_MAX_MONTHLY_SGD in effective_fields
        and PreferenceField.RENTAL_MODE in effective_fields
    )
    is_chinese = bool(re.search(r"[\u3400-\u9fff]", message))
    if operations:
        reply = (
            "已记录你明确提供的条件；后续结果以数据库检索为准。"
            if is_chinese
            else "I kept the requirements you stated. Any results will come from the listing database."
        )
    else:
        reply = (
            "这条补充还没有完全转成可核对的条件；你的原话和已有条件都已保留，未确认的内容不会当作已满足。"
            if is_chinese
            else "I have not fully converted this update into checkable requirements. Your original message and existing preferences are retained; unconfirmed details will not be treated as satisfied."
        )
    return EvidenceOnlyPreferenceFallback(
        reply=reply,
        patch=reconcile_patch(
            base_revision=state.revision,
            operations=tuple(operations),
            acknowledgements=tuple(acknowledgements),
            clarifications=tuple(clarifications),
        ),
        profile=profile,
        ready=ready,
    )


def _set(
    field: PreferenceField,
    value: object,
    strength: PreferenceStrength,
    client_message_id: str,
    evidence: str,
) -> PreferenceOperation:
    return PreferenceOperation(
        op="set",
        field=field,
        value=value,
        strength=strength,
        source_message_id=client_message_id,
        evidence_text=evidence,
    )
