"""Goal provenance and effect scope are separate, shared policy decisions.

This module neither interprets needs nor grants owner/source/budget authority.
Accepted goals may remain suspended; callers must still validate tool arguments.
"""
import re

from pydantic import BaseModel, ConfigDict


def current_goal_occurrence(message, goal, span):
    from api.domain.rental_followthrough import (
        current_response_occurrence,
        denied_task_execution_occurrence,
    )
    from api.domain.rental_selection import current_user_request_occurrence

    if goal.modality not in {'request', 'statement'}:
        return False
    query = getattr(goal, 'place_query', None)
    if query is not None:
        from api.domain.rental_user_choices import owned_assertion_clauses
        if (goal.kind != 'factual' or goal.modality != 'request'
                or not current_user_request_occurrence(message, goal.quote, span, personal_execution=False)
                or denied_task_execution_occurrence(message, span)
                or not any(query in clause and not denied_task_execution_occurrence(message, (low, high))
                    for clause, low, high in owned_assertion_clauses(message))):
            return False
    if goal.kind in {'factual', 'explanation', 'source_inspection'}:
        return current_response_occurrence(message, goal.quote, span) is not None
    if not current_user_request_occurrence(message, goal.quote, span, personal_execution=False):
        return False
    # Preserve the polarity of THIS goal. A separate stop governs effects,
    # rather than deleting an affirmative goal or its independent siblings.
    return not (goal.kind in {'personal_comparison', 'source_browse'}
        and denied_task_execution_occurrence(message, span))


def current_resume_scope(message, quote, span, goal_occurrences):
    """Compose existing control proof with exact model-proposed goal spans.

    No additional phrase router: at least one independent existing resume atom
    is required. Every other conjunct must be a complete current discovery
    request proposed by the model. The whole original sentence is mandatory,
    so an omitted qualifier cannot be discarded by quoting a favorable prefix.
    """
    from api.domain.rental_followthrough import (
        rental_search_control,
        valid_resume_quote,
    )
    from api.domain.rental_selection import current_user_request_occurrence
    from api.domain.requirement_semantics import assertion_sentence_scopes

    if (span is None or not 0 <= span[0] < span[1] <= len(message)
            or message[slice(*span)] != quote
            or rental_search_control(message) == 'pause'
            or not current_user_request_occurrence(message, quote, span, personal_execution=False)):
        return False
    if valid_resume_quote(quote, message):
        return True
    sentence = next(((low, high) for low, high in assertion_sentence_scopes(message)
        if low <= span[0] < high and span[1] <= high + 1
        and not message[low:span[0]].strip()
        and not message[min(span[1], high):high].strip()), None)
    if sentence is None:
        return False
    low, high = sentence
    if quote[-1:] in {'?', '？'} or message[high - 1:high] in {'?', '？'}:
        return False
    scopes = {(g.quote, tuple(s)) for g, s in goal_occurrences
        if g.kind in {'personal_comparison', 'source_browse'} and g.modality == 'request'
        and s is not None and current_goal_occurrence(message, g, s)}
    controls, requests = 0, 0
    clauses = list(re.finditer(r'[^，,]+', message[low:high]))
    if len(clauses) < 2:
        return False
    for index, clause in enumerate(clauses):
        text = clause.group().strip()
        start = low + clause.start() + len(clause.group()) - len(clause.group().lstrip())
        if index == 0 and rental_search_control(text) == 'resume' and valid_resume_quote(text, message):
            controls += 1
        elif (text, (start, start + len(text))) in scopes:
            requests += 1
        else:
            return False
    return bool(controls and requests)


class RentalEffectPolicy(BaseModel):
    """Necessary effect scope, never sufficient tool execution authority."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    goal_kinds: frozenset[str]
    search_paused: bool
    route_allowed: bool
    route_capability: bool

    @property
    def suspended_goal_kinds(self):
        suspended = set()
        if self.search_paused:
            suspended.update({'personal_comparison', 'source_browse'})
        if self.route_blocker():
            suspended.add('journey')
        return self.goal_kinds & suspended

    @property
    def communication_only(self):
        active = self.goal_kinds - self.suspended_goal_kinds
        return 'factual' in active and active <= {'needs', 'factual'}

    def discovery_blocker(self, *, personal=False):
        required = {'personal_comparison'} if personal else {'personal_comparison', 'source_browse'}
        if self.search_paused or not self.goal_kinds & required:
            return 'TASK.EXECUTION_NOT_AUTHORIZED'
        return None

    def route_blocker(self):
        if not self.route_allowed:
            return 'ROUTE.WORK_DEFERRED'
        if not self.route_capability:
            return 'TASK.ROUTE_CAPABILITY_NOT_ADMITTED'
        return None

    def tool_blocker(self, tool, *, owned_factual_place=False):
        if tool == 'places.lookup' and owned_factual_place and 'factual' in self.goal_kinds:
            return None
        if tool in {'commute.check', 'commute.compare', 'journey.plan'} and (reason := self.route_blocker()):
            return reason
        if tool == 'journey.plan':
            return None if 'journey' in self.goal_kinds else 'TASK.JOURNEY_PURPOSE_NOT_AUTHORIZED'
        if tool in {'places.lookup', 'commute.check', 'commute.compare'}:
            return self.discovery_blocker(personal=True)
        if tool == 'listings.search':
            return self.discovery_blocker()
        # Requirement and disclosed-source boundaries are validated against
        # canonical actions/IDs by the existing sole writer and source gate.
        if tool in {'preferences.propose', 'listings.detail'}:
            return None
        return 'TASK.UNREGISTERED_TOOL'
