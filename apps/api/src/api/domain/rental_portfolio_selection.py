"""One evidence-bound automatic objective, independent of search-list order.

Callers supply only current owned/read offer and route proofs. This module never
retrieves candidates, writes needs, infers missing amenities or changes a user's
explicit factual comparison set.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class PortfolioOption:
    key: str
    monthly_household_sgd: Decimal | None
    reference_minutes: float | None
    compatible: bool = True
    price_scope_verified: bool = True
    private_bathroom: bool | None = None
    positive_features: frozenset[str] = frozenset()
    reference_scenario: str | None = None
    comparison_family: str | None = None
    family_representative: bool = True
    stable_order: int = 0
    soft_compromise: tuple[int, int, int] = (0, 0, 0)
    liked: bool = False


@dataclass(frozen=True)
class SelectionObjective:
    priority: Literal['commute', 'price', 'comfort', 'balanced']
    count: int
    budget: Decimal | None = None
    hard_reference_minutes: float | None = None
    hard_private_bathroom: bool = False
    require_measured: bool = False
    explicit_priority: bool = False
    budget_target: Decimal | None = None
    budget_weight: int = 2
    ignored_value_features: frozenset[str] = frozenset()


@dataclass(frozen=True)
class PortfolioSelection:
    objective: SelectionObjective
    considered_ids: tuple[str, ...]
    selected_ids: tuple[str, ...]
    omissions: tuple[tuple[str, str], ...]
    quality_tradeoff_ids: tuple[str, ...] = ()
    mode: Literal['automatic', 'factual_comparison'] = 'automatic'

    def audit(self):
        return {'policy': 'current-evidence-portfolio-v4', 'mode': self.mode,
            'objective': self.objective.priority, 'explicit_priority': self.objective.explicit_priority,
            'considered_ids': list(self.considered_ids), 'selected_ids': list(self.selected_ids),
            'omissions': [{'listing_id': key, 'reason': reason} for key, reason in self.omissions],
            'quality_tradeoff_ids': list(self.quality_tradeoff_ids),
            'budget_target': str(self.objective.budget_target) if self.objective.budget_target else None,
            'ignored_value_features': sorted(self.objective.ignored_value_features),
            'portfolio_strategy': ('distinct_value_alternatives' if self.objective.budget_target is not None
                and not self.objective.explicit_priority else 'priority_order'),
            'claim_scope': 'current_owned_read_comparable_portfolio_not_global_optimum'}


def objective_for_state(state, *, count):
    from api.domain.advisor_ranking import prioritize_proximity
    from api.domain.preferences import PreferenceField as F
    values = {value.field: value for value in state.values}
    priority = values.get(F.PRIORITY)
    if prioritize_proximity(state) or priority and priority.value == 'commute':
        mode = 'commute'
    elif priority and priority.value == 'price':
        mode = 'price'
    elif priority and priority.value == 'comfort':
        mode = 'comfort'
    else:
        mode = 'balanced'
    party = values.get(F.HOUSEHOLD_OCCUPANTS)
    caps = [v for field in (F.BUDGET_MAX_MONTHLY_SGD, F.TWO_OCCUPANT_BUDGET)
        if (v := values.get(field)) is not None and v.strength == 'hard'
        and (field != F.TWO_OCCUPANT_BUDGET or party and party.value == 2)]
    from api.domain.budget_value import WEIGHTS, ignored_value_features, target_budget
    target = target_budget(state)
    limit = values.get(F.COMMUTE_MAX_MINUTES)
    bath = values.get(F.PRIVATE_BATHROOM_REQUIRED)
    destinations = {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}
    return SelectionObjective(priority=mode, count=count,
        budget=min(Decimal(str(v.value)) for v in caps) if caps else None,
        budget_target=Decimal(str(target.value)) if target else None,
        budget_weight=WEIGHTS[target.importance.value] if target else 2,
        ignored_value_features=ignored_value_features(state),
        hard_reference_minutes=float(limit.value) if limit and limit.strength == 'hard' else None,
        hard_private_bathroom=bool(bath and bath.value is True and bath.strength == 'hard'),
        require_measured=bool(destinations & values.keys()), explicit_priority=bool(priority))


def select_portfolio(options, objective, *, explicit_user_ids=None):
    """Filter hard proof first, compare the full authorized pool, then bound.

    Reference duration comparisons require an identical known scenario; an
    unknown route or amenity cannot silently score better. Explicit economy is
    the only mode in which lower rent is a positive ranking reward.
    """
    options = tuple(options)
    by_id = {option.key: option for option in options}
    if len(by_id) != len(options):
        raise ValueError('DUPLICATE_PORTFOLIO_OPTION')
    if explicit_user_ids is not None:
        ids = tuple(dict.fromkeys(explicit_user_ids))
        return PortfolioSelection(objective, tuple(by_id), tuple(key for key in ids if key in by_id),
            tuple((key, 'explicit_source_unavailable') for key in ids if key not in by_id), mode='factual_comparison')
    admitted, omitted = [], []
    for option in options:
        reason = ('known_condition_conflict' if not option.compatible else
            'party_monthly_price_or_scope_unproven' if option.monthly_household_sgd is None or not option.price_scope_verified else
            'over_budget' if objective.budget is not None and option.monthly_household_sgd > objective.budget else
            'hard_private_bathroom_unproven' if objective.hard_private_bathroom and option.private_bathroom is not True else
            'reference_measurement_unfinished' if objective.require_measured and option.reference_minutes is None else
            'over_reference_limit' if objective.hard_reference_minutes is not None and (option.reference_minutes is None or option.reference_minutes > objective.hard_reference_minutes) else None)
        if reason:
            omitted.append((option.key, reason))
        else:
            admitted.append(option)
    if objective.priority == 'commute' and admitted:
        scenarios = {option.reference_scenario for option in admitted}
        if None in scenarios or len(scenarios) != 1:
            # Do not pretend journeys from different queries are ordinal peers.
            return PortfolioSelection(objective, tuple(by_id), (), tuple(omitted) +
                tuple((option.key, 'reference_scenarios_not_comparable') for option in admitted))
    def valued_features(option):
        return option.positive_features - objective.ignored_value_features

    def key(option):
        quality = -len(valued_features(option))
        measured = (option.reference_minutes is None, option.reference_minutes or 0)
        if objective.budget_target is not None:
            from api.domain.budget_value import value_loss
            loss = value_loss(amount=option.monthly_household_sgd, target=objective.budget_target,
                weight=objective.budget_weight, soft_losses=option.soft_compromise,
                positive_features=valued_features(option))
            # Explicit priorities still determine how the user trades cost or
            # travel against comfort; default destination context is not consent
            # to pay any premium for a marginally shorter trip.
            priority = ((option.monthly_household_sgd,) if objective.priority == 'price'
                else measured if objective.priority == 'commute' and objective.explicit_priority else ())
            return (*priority, loss, *measured, not option.liked,
                option.monthly_household_sgd, not option.family_representative, option.stable_order, option.key)
        if objective.priority == 'commute':
            return (option.soft_compromise, *measured, not option.liked, quality, not option.family_representative, option.stable_order, option.key)
        if objective.priority == 'price':
            return (option.soft_compromise, option.monthly_household_sgd, not option.liked, quality, *measured, not option.family_representative, option.stable_order, option.key)
        return (option.soft_compromise, quality, *measured, not option.liked, not option.family_representative, option.stable_order, option.key)
    ordered = []
    seen_families = set()
    for option in sorted(admitted, key=key):
        family = option.comparison_family or option.key
        if family in seen_families:
            omitted.append((option.key, 'similar_advertisement_family'))
            continue
        seen_families.add(family)
        ordered.append(option)
    selected = ordered[:max(0, objective.count)]
    if objective.budget_target is not None and not objective.explicit_priority and len(selected) > 1:
        selected = distinct_value_alternatives(ordered, objective, key=key)
    if (objective.budget_target is not None and len(selected) >= 2
            and selected[0].monthly_household_sgd > objective.budget_target
            and not any(o.monthly_household_sgd <= objective.budget_target for o in selected)):
        reference = next((o for o in ordered if o.monthly_household_sgd <= objective.budget_target), None)
        if reference is not None:
            selected[-1] = reference
    excluded = [option for option in ordered if option not in selected]
    supported_features = frozenset().union(*(valued_features(chosen) for chosen in selected))
    tradeoffs = tuple(option.key for option in excluded if objective.priority == 'commute'
        and valued_features(option) - supported_features
        and any(option.reference_minutes > chosen.reference_minutes for chosen in selected))
    omitted.extend((option.key, 'farther_evidenced_quality_tradeoff' if option.key in tradeoffs else
        'requested_count_after_objective_comparison') for option in excluded)
    return PortfolioSelection(objective, tuple(by_id), tuple(option.key for option in selected),
        tuple(omitted), tradeoffs)


def distinct_value_alternatives(ordered, objective, *, key):
    """Keep the lead, then show real choices instead of near-identical runners-up.

    Inputs have already passed admission and family deduplication. Unknown or
    different route scenarios cannot establish dominance or a time advantage.
    This is a bounded portfolio over read evidence, not a market-wide optimum.
    """
    def features(option):
        return option.positive_features - objective.ignored_value_features

    def comparable(a, b):
        return (a.reference_minutes is not None and b.reference_minutes is not None
            and a.reference_scenario is not None and a.reference_scenario == b.reference_scenario)

    def dominates(a, b):
        if not comparable(a, b) and (a.reference_minutes is not None or b.reference_minutes is not None):
            return False
        costs = a.monthly_household_sgd <= b.monthly_household_sgd
        needs = all(x <= y for x, y in zip(a.soft_compromise, b.soft_compromise, strict=True))
        room = features(a) >= features(b)
        journey = not comparable(a, b) or a.reference_minutes <= b.reference_minutes
        strictly = (a.monthly_household_sgd < b.monthly_household_sgd or a.soft_compromise != b.soft_compromise
            or features(a) > features(b) or comparable(a, b) and a.reference_minutes < b.reference_minutes)
        return costs and needs and room and journey and strictly

    lead = ordered[0]
    frontier = [o for o in ordered if not any(dominates(other, o) for other in ordered if other != o)]
    selected = [lead]
    cheaper = [o for o in frontier if o.monthly_household_sgd < lead.monthly_household_sgd]
    faster = [o for o in frontier if comparable(o, lead) and o.reference_minutes < lead.reference_minutes]
    better_features = [o for o in frontier if features(o) - features(lead)]
    choices = (sorted(cheaper, key=lambda o: (o.monthly_household_sgd, key(o))),
        sorted(faster, key=lambda o: (o.reference_minutes, key(o))),
        sorted(better_features, key=key), ordered)
    for candidates in choices:
        candidate = next((o for o in candidates if o not in selected), None)
        if candidate is not None and len(selected) < objective.count:
            selected.append(candidate)
    for option in ordered:
        if len(selected) >= objective.count:
            break
        if option not in selected:
            selected.append(option)
    return selected


@dataclass(frozen=True)
class RelativeAdvantages:
    monthly_saving_sgd: Decimal | None = None
    reference_minutes_saved: float | None = None
    additional_features: frozenset[str] = frozenset()


def relative_advantages(lead, option, objective):
    """Evidence comparison only; no willingness-to-pay or global best claim."""
    saving = (lead.monthly_household_sgd - option.monthly_household_sgd
        if lead.price_scope_verified and option.price_scope_verified
        and lead.monthly_household_sgd is not None and option.monthly_household_sgd is not None else None)
    minutes = (lead.reference_minutes - option.reference_minutes
        if lead.reference_minutes is not None and option.reference_minutes is not None
        and lead.reference_scenario is not None and lead.reference_scenario == option.reference_scenario else None)
    return RelativeAdvantages(monthly_saving_sgd=saving if saving is not None and saving > 0 else None,
        reference_minutes_saved=minutes if minutes is not None and minutes > 0 else None,
        additional_features=option.positive_features - lead.positive_features - objective.ignored_value_features)
