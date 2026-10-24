"""Source-native category vocabulary, not a classifier over user conversation.

Declarations are advertisement evidence, never independent verification. Unknown
labels stay unknown; agent boilerplate in descriptions is not a category label.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict


class SourceScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    value: Literal["room", "whole_unit", "unknown", "conflict"] = "unknown"
    references: tuple[str, ...] = ()


LABELS = {
    "room": "room", "common room": "room", "master room": "room",
    "床位出租": "room", "床位租房": "room", "搭房": "room",
    "单间租房": "room", "单间出租": "room", "普通房": "room", "主人房": "room",
    "whole_unit": "whole_unit", "whole unit": "whole_unit",
    "整套租房": "whole_unit", "整套出租": "whole_unit", "整租": "whole_unit",
}


def source_scope(payload: dict) -> SourceScope:
    details = payload.get("source_details") or {}
    labeled = details.get("labeled_fields") or {}
    evidence = payload.get("source_evidence") or {}
    fields = {
        "room_type": payload.get("room_type"),
        "source_details.category": details.get("category"),
        "source_details.labeled_fields.分类": labeled.get("分类"),
        "source_evidence.category": evidence.get("category"),
    }
    found = [(k, LABELS[str(v).strip().casefold()]) for k, v in fields.items()
             if str(v).strip().casefold() in LABELS]
    values = {v for _, v in found}
    return SourceScope(value="conflict" if len(values) > 1 else next(iter(values), "unknown"),
                       references=tuple("observation.normalization_metadata." + k for k, _ in found))
