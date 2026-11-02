"""Read-only adjacent question coverage, never a source selector or permission."""
import re
from dataclasses import dataclass
from types import SimpleNamespace

from api.domain.rental_followthrough import (
    current_response_occurrence,
    denied_task_execution_occurrence,
    owned_presentation_acts,
    owned_task_request_scopes,
    source_content_response_occurrences,
)
from api.domain.requirement_semantics import assertion_sentence_scopes


@dataclass(frozen=True)
class SourcePresentationCoverage:
    quotes: tuple[str, ...]
    pending_response_quotes: tuple[str, ...] = ()
    content_response_spans: tuple[tuple[int, int], ...] = ()


def source_presentation_coverage(message, task_state, *, source_refs=()):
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
    from api.domain.rental_source_questions import (
        complete_source_content_response_topics,
    )

    content_occurrences = tuple(source_content_response_occurrences(message))
    quotes, pending, content_spans = [], [], []
    # Accepted source goals may themselves point into a full contingency.
    # Classify EACH base occurrence before the unique-adjacent-frame fast exit;
    # otherwise full/multiple typed quotes bypass complete predicate coverage.
    for source_goal in goals:
        bound = ()
        if (source_goal.actor == 'current_user' and source_goal.modality == 'request'
                and len(source_goal.listing_ids) == 1
                and current_response_occurrence(message, source_goal.quote, source_goal.span) is not None):
            low = source_goal.span[0] + len(source_goal.quote) - len(source_goal.quote.lstrip())
            high = source_goal.span[0] + len(source_goal.quote.rstrip(' \t\r\n。；;.!！'))
            bound = tuple(item for item in content_occurrences
                if item.span[0] <= low < high <= item.span[1]
                or low <= item.span[0] < item.span[1] <= high)
        unsupported = tuple(item for item in bound if not complete_source_content_response_topics(item))
        if unsupported:
            pending.extend(item.quote for item in unsupported)
            continue
        quotes.append(source_goal.quote)
        quotes.extend(item.quote for item in bound)
        content_spans.extend(item.span for item in bound)
    base = SourcePresentationCoverage(tuple(dict.fromkeys(quotes)),
        tuple(dict.fromkeys(pending)), tuple(dict.fromkeys(content_spans)))
    if base.pending_response_quotes:
        return base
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
    content_responses = {(item.quote, item.span): item for item in content_occurrences}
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
        content_response = content_responses.get((raw, (a, b)))
        if (not raw or not (anaphoric_source_question(raw) or content_response)
                or source_ordinals(raw)):
            continue
        if content_response and re.search(r'另一|其他|其它|别的|別的|\b(?:another|other)\b', raw, re.IGNORECASE):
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
        if content_response:
            # Its predicate is communication about whatever THIS source says,
            # not a hypothetical rental-world fact. Keep the whole condition
            # as presentation material, never just a topic-free consequent.
            if complete_source_content_response_topics(content_response):
                return SourcePresentationCoverage((*base.quotes, raw),
                    content_response_spans=(*base.content_response_spans, content_response.span))
            return SourcePresentationCoverage(base.quotes, (raw,))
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
            return SourcePresentationCoverage((*base.quotes, *acts))
    return base


def source_presentation_quotes(message, task_state, *, source_refs=()):
    return source_presentation_coverage(message, task_state, source_refs=source_refs).quotes
