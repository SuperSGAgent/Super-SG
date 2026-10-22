"""Resolve competing proposals before constructing the strict atomic patch.

No persistence or model calls. This is not a second language parser: candidates
must still pass the canonical evidence/domain validator before they can execute.
Conflicting values are never resolved merely by list order.
"""
from collections import defaultdict

from api.domain.preferences import (
    PreferenceClarification,
    PreferencePatch,
)


def reconcile_patch(*, base_revision, operations=(), clarifications=(), acknowledgements=()):
    grouped = defaultdict(list)
    for op in operations:
        grouped[op.field].append(op)
    pending = {item.field: item for item in clarifications}
    accepted = []
    for field, candidates in grouped.items():
        signatures = {(op.op, repr(op.value), op.strength) for op in candidates}
        if len(signatures) != 1:
            # Preserve uncertainty; do not choose a weaker hard condition by order.
            first = candidates[0]
            pending[field] = PreferenceClarification(
                field=field, source_message_id=first.source_message_id,
                evidence_text=first.evidence_text,
                reason="本轮对同一条件有不同要求，请确认最终采用哪一个。",
            )
            continue
        chosen = next((op for op in candidates if op.importance is not None), candidates[0])
        accepted.append(chosen)
        # A validated operation has resolved this topic; don't also ask it again.
        pending.pop(field, None)
    active = {op.field for op in accepted if op.op == "set"}
    acks = {a.field: a for a in acknowledgements if a.field not in active}
    for field in acks:
        pending.pop(field, None)
    return PreferencePatch(base_revision=base_revision, operations=tuple(accepted),
        clarifications=tuple(pending.values()), acknowledgements=tuple(acks.values()))
