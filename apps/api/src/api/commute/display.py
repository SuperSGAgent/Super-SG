"""Measured duration display rules shared by all business adapters."""

from decimal import ROUND_HALF_UP, Decimal


def display_minutes(value, places=0):
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError("ANSWER.INVALID_MEASUREMENT")
    return float(number.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def admissible_duration_values(value):
    # Retain legacy nearest-even ties, while current display uses half-up.
    # This accepts only exact,1-decimal or nearest whole-minute representations
    # of THIS measurement, not an arbitrary error tolerance or another plan.
    return {value, round(value, 1), round(value), display_minutes(value), display_minutes(value, 1)}


def duration_display_hints(route):
    hints = {"rounding": "nearest whole minute, half-up", "itineraries": []}
    mean = route.get("comparison", {}).get("mean_minutes")
    if mean is not None:
        hints["mean_minutes"] = display_minutes(mean)
    for index, item in enumerate(route.get("itineraries", [])):
        row = {"index": index}
        for field, output in (("total_seconds", "total_minutes"), ("walking_seconds", "walking_minutes")):
            if item.get(field) is not None:
                row[output] = display_minutes(item[field] / 60)
        hints["itineraries"].append(row)
    return hints
