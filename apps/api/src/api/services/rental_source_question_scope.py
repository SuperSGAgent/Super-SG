"""Read-only adjacent question coverage, never a source selector or permission."""
import re
from types import SimpleNamespace

from api.domain.rental_followthrough import (
    current_response_occurrence,
    denied_task_execution_occurrence,
    owned_presentation_acts,
    owned_task_request_scopes,
)
from api.domain.requirement_semantics import assertion_sentence_scopes


def source_presentation_quotes(message, task_state, *, source_refs=()):
    """A unique accepted source act can own its immediate anaphoric question.

    The original accepted selector and original question are independently
    current. Unknown intervening text, another selector, quotation, attribution
    and hypothetical premises cannot donate presentation coverage. No result
    changes the accepted goal, selected ID, tool plan or saved preferences.
    """
    from api.services.rental_source_consultation import (
        anaphoric_source_question,
        source_ordinals,
    )
    purpose = getattr(task_state, 'purpose', None)
    goals = tuple(g for g in getattr(purpose, 'goals', ()) if g.kind == 'source_inspection')
    base = tuple(g.quote for g in goals)
    if len(goals) != 1 or len(goals[0].listing_ids) != 1:
        return base
    goal = goals[0]
    if (goal.actor != 'current_user' or goal.modality != 'request'
            or current_response_occurrence(message, goal.quote, goal.span) is None
            or any(g.kind in {'owned_comparison', 'source_browse', 'source_inspection'}
                and g is not goal for g in getattr(purpose, 'goals', ()))):
        return base
    scopes = tuple(assertion_sentence_scopes(message))
    origin = next((i for i, (a, b) in enumerate(scopes)
        if a <= goal.span[0] < goal.span[1] <= b), None)
    if origin is None:
        return base
    # Only the remainder of the accepted frame or its immediately next strong
    # sentence. A later question cannot jump across another topic or source.
    for index in (origin, origin + 1):
        if index >= len(scopes):
            continue
        a, b = scopes[index]
        a = max(a, goal.span[1])
        while a < b and message[a] in ' \t\r\n，,：:。':
            a += 1
        raw = message[a:b].strip()
        b = a + len(raw)
        if not raw or not anaphoric_source_question(raw) or source_ordinals(raw):
            continue
        from api.services.rental_source_scope import aliases
        # Known other-source names are not anaphoric evidence for this goal.
        # This is a refusal only: it neither selects nor exposes another ID.
        if any(str(ref.get('listing_id')) != goal.listing_ids[0]
                and any(name.casefold() in raw.casefold() for name in aliases(SimpleNamespace(
                    title=ref.get('title', ''), address=ref.get('displayed_name', ''))))
                for ref in source_refs):
            continue
        gap = message[goal.span[1]:a]
        bridge_ok = True
        for clause in re.finditer(r'[^\s，,：:。；;!?！？\n]+', gap):
            span = (goal.span[1] + clause.start(), goal.span[1] + clause.end())
            if not denied_task_execution_occurrence(message, span):
                bridge_ok = False
                break
        if not bridge_ok:
            continue
        if current_response_occurrence(message, raw, (a, b)) is None:
            continue
        # This stricter assertion view excludes hypothetical questions even
        # when communication about a hypothetical would otherwise be lawful.
        covered = set()
        for text, start in owned_task_request_scopes(message):
            covered.update(range(start, start + len(text)))
        if any(i not in covered and not re.match(r'[\s，,。；;!?！？]', message[i])
                for i in range(a, b)):
            continue
        acts = tuple(act.quote for act in owned_presentation_acts(message)
            if a <= act.start < act.end <= b
            and current_response_occurrence(message, act.quote, (act.start, act.end)) is not None)
        if acts:
            return (*base, *acts)
    return base
