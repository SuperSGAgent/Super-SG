"""Offer evidence and reversible adviser defaults, never price-based user intent."""

import re

from api.domain.preferences import PreferenceField as F

PRIVATE_CATEGORIES = {
    "单间租房",
    "单间出租",
    "普通房",
    "主人房",
    "common room",
    "master room",
    "private room",
}
BED_CATEGORIES = {"床位出租", "床位租房", "床位", "bedspace", "bed space"}
SHARED_CATEGORIES = {"搭房", "搭房出租", "shared bedroom", "sharing room"}


def source_privacy(metadata):
    details = metadata.get("source_details") or {}
    labeled = details.get("labeled_fields") or {}
    raw = metadata.get("source_evidence") or {}
    labels = [
        metadata.get("room_type"),
        details.get("category"),
        labeled.get("分类"),
        raw.get("category"),
    ]
    found = set()
    for value in labels:
        label = str(value or "").strip().casefold()
        if label in PRIVATE_CATEGORIES:
            found.add("private_room")
        elif label in BED_CATEGORIES:
            found.add("bedspace")
        elif label in SHARED_CATEGORIES:
            found.add("shared_room")
    return found


def privacy_evidence(positive, metadata, effective_type):
    if effective_type == "whole_unit":
        return "whole_unit", False
    native = source_privacy(metadata)
    # Bed/shared-room wording can describe one bedroom inside a shared flat;
    # it cannot be upgraded to an exclusive bedroom from a portal category.
    bed = bool(re.search(r"床位|bed\s*space|bedspace", positive, re.IGNORECASE))
    sharing = bool(
        re.search(
            r"搭房|共用卧室|同住一间|shared bedroom|sharing (?:a )?room",
            positive,
            re.IGNORECASE,
        )
    )
    private = bool(
        re.search(
            r"独立(?:卧室|房间|普通房)|独享|单间|普通房|主人房|private (?:bed)?room|common room|master (?:bed)?room",
            positive,
            re.IGNORECASE,
        )
    )
    if len(native) > 1 or ((native & {"bedspace", "shared_room"}) and private):
        return "unknown", True
    # A portal's broad single-room category is weaker than an explicit bed/sharing offer.
    if bed:
        return "bedspace", False
    if sharing:
        return "shared_room", False
    if native:
        return next(iter(native)), False
    return ("private_room" if private else "unknown"), False


def private_room_default(state):
    values = {v.field: v.value for v in state.values}
    # Explicit whole-unit, bed-sharing, any privacy, or larger family choices win.
    return (
        F.RENTAL_PRIVACY not in values
        and values.get(F.RENTAL_MODE) not in {"whole_unit", "any"}
        and int(values.get(F.HOUSEHOLD_OCCUPANTS, 1)) <= 2
        and state.profile.value != "family"
    )


def provisional_private_candidate(facts):
    return not facts.privacy_conflict and not facts.multiple_addresses and facts.privacy in {"private_room", "unknown"}


def multiple_source_addresses(text: str) -> bool:
    """Explicit postal-labelled distinct premises cannot share one rent quote.

    This only rejects association; it does not assign any property's coordinates.
    """
    codes = set(re.findall(
        r"(?:邮编|postal(?:\s+code)?|Singapore|S\s*\()\s*[:：]?\s*(\d{6})(?!\d)",
        text, re.IGNORECASE))
    return len(codes) > 1
