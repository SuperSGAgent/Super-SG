"""Shared target-budget tradeoff heuristic; no preference or eligibility edits."""
from decimal import Decimal

from api.domain.preferences import PreferenceField as F

WEIGHTS = {'primary': 3, 'important': 2, 'nice_to_have': 1}


def target_budget(state):
    return next((v for v in state.values if v.field == F.BUDGET_TARGET_MONTHLY_SGD
        and v.strength == 'soft' and Decimal(str(v.value)) > 0), None)


def ignored_value_features(state):
    """An explicit lack of need is not willingness to pay for an amenity.

    Facts remain publishable. Refusal to answer alone is not a dislike, and a
    soft positive preference remains valuable. Only supported canonical fields
    are mapped; unstructured feedback cannot silently change weights.
    """
    values = {v.field: v.value for v in state.values}
    flexible = {a.field for a in state.consultation.acknowledgements if a.status == 'flexible'}
    ignored = set()
    if values.get(F.PRIVATE_BATHROOM_REQUIRED) is False or F.PRIVATE_BATHROOM_REQUIRED in flexible:
        ignored.add('private_bathroom')
    if F.AMENITIES in flexible:
        ignored.add('window')
    return frozenset(ignored)


def nonbudget_losses(evaluation):
    if evaluation is None:
        return (0, 0, 0)
    missed = {c.criterion: c.importance.value for c in evaluation.criteria
        if c.severity == 'soft' and c.result == 'fail'
        and c.criterion != F.BUDGET_TARGET_MONTHLY_SGD}
    return tuple(sum(v == importance for v in missed.values())
        for importance in ('primary', 'important', 'nice_to_have'))


def value_loss(*, amount, target, weight=2, soft_losses=(0, 0, 0), positive_features=()):
    """No arbitrary expansion cap and no reward for spending more or up to target.

    Missing price cannot enter the scored comparison. Room-feature evidence is
    bounded so longer advertisements do not overwhelm cost or accepted needs.
    """
    if amount is None:
        return None
    premium = max(Decimal(0), (amount - target) / target)
    quality = Decimal(min(2, len(set(positive_features)))) / 2
    misses = sum(weight * count for weight, count in zip((3, 2, 1), soft_losses, strict=True))
    return Decimal(misses) + premium * (2 * weight) - quality


def listing_value_loss(row, state, *, evaluation=None, amount=None):
    from api.domain.rental_decision import qualified_price_for
    from api.domain.room_quality import published_room_quality
    target = target_budget(state)
    if target is None:
        return None
    if amount is None:
        price = qualified_price_for(row, state=state)
        amount = price.amount if price else None
    features = published_room_quality(row).features
    return value_loss(amount=amount, target=Decimal(str(target.value)),
        weight=WEIGHTS[target.importance.value],
        soft_losses=nonbudget_losses(evaluation or row.advisor_evaluation),
        positive_features=(f.feature for f in features if f.value is True
            and f.feature not in ignored_value_features(state)))
