import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

AUTO_UPDATE_THRESHOLD = 0.95
REVIEW_THRESHOLD = 0.80
STAGED_DUPLICATE_THRESHOLD = 0.85


def _text(value: object) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).lower()
    return " ".join(re.findall(r"[\w]+", normalized))


def _text_score(left: object, right: object) -> float:
    first, second = _text(left), _text(right)
    if not first or not second:
        return 0.0
    return SequenceMatcher(None, first, second).ratio()


def _rent_score(left: object, right: object) -> float:
    try:
        first, second = float(left), float(right)
    except (TypeError, ValueError):
        return 0.0
    if first <= 0 or second <= 0:
        return 0.0
    return max(0.0, 1 - abs(first - second) / max(first, second))


def listing_similarity(
    incoming: dict[str, Any],
    candidate: dict[str, Any],
    *,
    incoming_image_hashes: set[str] | None = None,
    candidate_image_hashes: set[str] | None = None,
) -> tuple[float, dict[str, float | bool]]:
    """Score conservative listing identity signals without an external model."""
    address = _text_score(incoming.get("address"), candidate.get("address"))
    title = _text_score(incoming.get("title"), candidate.get("title"))
    description = _text_score(incoming.get("description"), candidate.get("description"))
    rent = _rent_score(incoming.get("asking_rent"), candidate.get("asking_rent"))
    bedrooms = float(
        incoming.get("bedrooms") is not None
        and incoming.get("bedrooms") == candidate.get("bedrooms")
    )
    image_match = bool(
        (incoming_image_hashes or set()) & (candidate_image_hashes or set())
    )
    score = (
        address * 0.35
        + title * 0.15
        + description * 0.15
        + rent * 0.15
        + bedrooms * 0.10
        + float(image_match) * 0.10
    )
    signals: dict[str, float | bool] = {
        "address": round(address, 4),
        "title": round(title, 4),
        "description": round(description, 4),
        "rent": round(rent, 4),
        "bedrooms": bool(bedrooms),
        "image_match": image_match,
    }
    # Automatic association requires exact normalized address plus shared media.
    # Text similarity alone can only suggest a record for human review.
    if address < 1 or not image_match:
        score = min(score, AUTO_UPDATE_THRESHOLD - 0.0001)
    return round(score, 4), signals


def match_resolution(score: float) -> str:
    if score >= AUTO_UPDATE_THRESHOLD:
        return "auto_update"
    if score >= REVIEW_THRESHOLD:
        return "review"
    return "new"


def is_staged_duplicate(score: float, signals: dict[str, float | bool]) -> bool:
    """Suppress republished staging ads only when identity evidence is strong."""
    return bool(
        score >= STAGED_DUPLICATE_THRESHOLD
        and signals.get("address") == 1.0
        and signals.get("image_match") is True
        and float(signals.get("description") or 0) >= 0.95
        and float(signals.get("rent") or 0) >= 0.95
    )
