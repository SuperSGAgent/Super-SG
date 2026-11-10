"""One rental-owned progressive decision view; no tool or state mutations.

Eligibility is compatibility with current advertised conditions, not vacancy,
owner confirmation, exact door-to-door compliance or a global optimality claim.
"""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from api.domain.preferences import PreferenceField
from api.domain.rental_decision import RentalDecision
from api.domain.rental_owned_goals import OwnedGoalContinuationRef
from api.domain.rental_update_obligation import CurrentUpdateObligation


class MaterialQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    topic: str
    text: str
    signature: str
    candidate_ids: tuple[str, ...]
    source_references: tuple[str, ...]
    optional: bool = True
    target_fields: tuple[PreferenceField, ...] = ()


class ProgressiveRentalPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    eligible_ids: tuple[str, ...]
    needs_clarification_ids: tuple[str, ...]
    excluded_ids: tuple[str, ...]
    source_pending_ids: tuple[str, ...]
    question: MaterialQuestion | None = None
    action: Literal["compare_eligible", "ask_user", "verify_source", "no_compatible_candidates", "question_already_addressed"]
    complete: bool = False
    instruction: str = (
        "Eligible means compatible with current advertised conditions, not vacancy or owner confirmation. "
        "Never attach restricted unresolved or excluded homes as personalized advice/preview cards. "
        "Prefer compatible alternatives; ask at most one material optional question when those are unavailable. "
        "A user cannot confirm missing property facts. No hard limit is relaxed, and scoped coverage is not market absence."
    )


_QUESTIONS = {
    "smoking": "这批广告明确禁止吸烟。实际入住者吸烟吗？你也可以不回答，我会优先比较没有这项限制的选择。",
    "occupant_gender": "目前读到的广告有性别限制。你愿意说明实际入住者是否符合吗？不方便回答的话，我会继续只比较没有这项限制的房源。",
    "tenant_qualification": "目前候选有明确的入住资格限制。你愿意确认是否符合广告条件吗？也可以不回答，我会优先找没有这类限制的选择。",
    "occupants": "这批广告限制一人入住，你实际打算几个人住？",
    "cooking": "目前候选对做饭有限制。你需要正常做饭、只需小煮，还是不需要做饭？我会据此继续筛选。",
    "visitors": "目前候选不允许访客，你可以接受吗？不能接受的话我会排除这些，继续找其他选择。",
    "overnight_visitors": "目前候选不允许访客留宿，你可以接受吗？白天来访的规定还要另按广告核对。",
    "pets": "这批广告不允许宠物，你入住时会带宠物吗？不会带的话就不影响这项条件。",
    "landlord_resident": "目前候选需要与屋主同住，你可以接受吗？不接受的话我会按这个条件继续找。",
}


def progressive_plan(decisions: tuple[RentalDecision, ...] | list[RentalDecision], state,
                     *, message: str = "", previously_asked=(), preferred_ids=(), eligibility_answers=()) -> ProgressiveRentalPlan:
    """Partition once; ask only when a real frontier condition blocks choices.

    `previously_asked` contains semantic question signatures, not model phrases.
    Existing flexible/declined acknowledgements suppress preference questions.
    No sensitive tenant attribute is inferred, required or persisted here.
    """
    eligible = tuple(d.listing_id for d in decisions if d.eligibility == "eligible")
    pending = tuple(d.listing_id for d in decisions if d.eligibility == "needs_clarification")
    excluded = tuple(d.listing_id for d in decisions if d.eligibility == "excluded")
    source = tuple(d.listing_id for d in decisions if d.eligibility != "excluded"
                   and any(c.outcome == "needs_source" for c in d.conditions))
    common = {"eligible_ids": eligible, "needs_clarification_ids": pending,
              "excluded_ids": excluded, "source_pending_ids": source}
    preferred = {str(i) for i in preferred_ids}
    preferred_pending = {d.listing_id for d in decisions if d.listing_id in preferred
        and d.eligibility == "needs_clarification" and any(c.outcome == "needs_user" for c in d.conditions)}
    # Source-linked proximity priority may justify ONE material question before
    # returning only distant compatible ads. Hints are not verified commutes.
    if eligible and (not preferred_pending or any(i in preferred for i in eligible)):
        return ProgressiveRentalPlan(**common, action="compare_eligible")
    acknowledged = {a.field.value for a in state.consultation.acknowledgements
                    if a.status in {"flexible", "declined"}}
    # Explicitly declining disclosure applies only to the current relevant topic;
    # it does not make the advertisement condition satisfied or mutate state.
    import re
    decline = bool(re.search(r"不(?:想|愿意|方便)(?:回答|透露|说明)|不回答|不透露|不说(?:性别|国籍)|prefer not to (?:say|answer|disclose)", message, re.IGNORECASE))
    topics = {}
    for d in decisions:
        if d.eligibility == "excluded" or (eligible and preferred_pending and d.listing_id not in preferred_pending):
            continue
        # A user cannot repair contradictory or unparsed advertisement rules
        # by revealing more personal attributes. Resolve source prerequisites
        # first; bounded unknown-price exploration retains its existing scope.
        if any(c.outcome == "needs_source" and c.topic != "party_monthly_price" for c in d.conditions):
            continue
        for c in d.conditions:
            if c.outcome == "needs_user" and c.topic in _QUESTIONS and c.user_field not in acknowledged:
                topics.setdefault(c.topic, []).append((d, c))
    previously_asked = set(previously_asked)
    declined_topics = {a.topic for a in eligibility_answers if a.status == "declined"}
    candidates = []
    for topic, members in topics.items():
        if topic in declined_topics:
            continue
        signature = hashlib.sha256(json.dumps({
            "version": "rental-progressive-v1", "topic": topic,
            "requirements": sorted({c.required_value for _, c in members if c.required_value}),
            "accepted": sorted((p.field.value, str(p.value), p.strength.value) for p in state.values
                if p.field.value in {c.user_field for _, c in members}),
        }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if signature in previously_asked or decline:
            continue
        candidates.append((len({d.listing_id for d, _ in members}), topic, signature, members))
    if candidates:
        # Stable materiality: actual affected candidates, then a fixed topic tie.
        priority = {"occupant_gender": 100, "occupants": 95, "tenant_qualification": 90,
                    "cooking": 80, "landlord_resident": 70, "visitors": 60, "overnight_visitors": 55, "pets": 85, "smoking": 82}
        def impact(item):
            count, topic, _, members = item
            resolved = sum(all(c.outcome != "needs_user" or c.topic == topic
                for c in d.conditions) for d in {d.listing_id: d for d, _ in members}.values())
            nonsensitive = topic not in {"occupant_gender", "tenant_qualification"}
            return resolved, count, nonsensitive, priority[topic], topic
        _, topic, signature, members = max(candidates, key=impact)
        count = len({d.listing_id for d, _ in members})
        text = f'当前候选中有{count}条广告包含这项入住限制；这不代表所有房源都有同样限制。' + _QUESTIONS[topic]
        if topic in {"occupant_gender", "tenant_qualification"}:
            source_rules = tuple(dict.fromkeys(c.quote for _, c in members if c.quote))[:2]
            if source_rules:
                text = "目前广告写了“" + "”、“".join(q[:80] for q in source_rules) + "”。" + text
        question = MaterialQuestion(topic=topic, text=text, signature=signature,
            candidate_ids=tuple(dict.fromkeys(d.listing_id for d, _ in members)),
            source_references=tuple(dict.fromkeys(c.reference for _, c in members)))
        return ProgressiveRentalPlan(**common, action="ask_user", question=question)
    if eligible:
        return ProgressiveRentalPlan(**common, action="compare_eligible")
    action = "verify_source" if source else "question_already_addressed" if topics else "no_compatible_candidates"
    return ProgressiveRentalPlan(**common, action=action)


class ComparisonCoverage(BaseModel):
    """The actual authorized worklist, not the display count or inventory size."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    listing_ids: tuple[str, ...] = ()
    requested_count: int = 0
    checked_count: int = 0
    attempted_ids: tuple[str, ...] = ()
    excluded_ids: tuple[str, ...] = ()
    next_offset: int | None = None
    continuation_available: bool = False
    batch_stop_reason: str | None = None
    preference_identity: str
    catalog_revision: str | None = None


class RentalTaskGoal(BaseModel):
    """Model-proposed owned purpose, not a permission or accepted preference."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal['needs', 'personal_comparison', 'source_inspection', 'owned_comparison', 'explanation', 'factual', 'journey', 'contact_preparation', 'source_browse']
    quote: str
    span: tuple[int, int]
    actor: Literal['current_user']
    modality: Literal['request', 'statement', 'quoted', 'hypothetical', 'denied']
    listing_ids: tuple[str, ...] = ()
    requested_facets: tuple[Literal['air_conditioning', 'window', 'private_bathroom', 'room_area_sqm', 'bed_size', 'fan'], ...] = ()
    display_count: int = 3
    requested_count: int | None = None
    comparison_count: int = 4
    original_text: bool = False
    journey_detail: Literal['duration', 'itinerary'] | None = None
    place_query: str | None = None


class RentalTaskContext(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal['rental-task-context-v1']
    goals: tuple[RentalTaskGoal, ...]
    control: Literal['unchanged', 'pause', 'resume'] = 'unchanged'
    control_quote: str | None = None
    control_span: tuple[int, int] | None = None


class TaskGoalProposalV2(BaseModel):
    """Semantic proposal only: no owner, goal ID, span or default authority."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    actor: Literal['current_user']
    modality: Literal['request', 'statement', 'quoted', 'hypothetical', 'denied']
    quote: str = Field(min_length=1, max_length=2000)
    occurrence: int | None = Field(default=None, strict=True, ge=0)


class NeedsGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['needs']


class PersonalGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['personal_comparison'] = Field(description=
        'Current request for housing help, including a sparse opening wanting to rent near a school/workplace. Register this goal before intake is complete; the server gates execution. Preference-only follow-up answers are needs; quoted/hypothetical/denied wishes do not authorize search.')
    display_count: int = Field(default=3, strict=True, ge=1, le=3)
    requested_count: int | None = Field(default=None, strict=True, ge=1, le=100)
    comparison_count: int = Field(default=4, strict=True, ge=1, le=4)


class SourceGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['source_inspection', 'explanation'] = Field(
        description='Listing-bound only: source_inspection reads disclosed advertisements; explanation explains a disclosed listing selection or rejection. General term definitions, school/place provenance and questions about saved needs are factual, not listing explanation. Never add an explanation goal merely because the user asks why or asks for evidence.')
    listing_ids: tuple[str, ...] = Field(default=(), max_length=3)
    requested_facets: tuple[Literal['air_conditioning', 'window', 'private_bathroom', 'room_area_sqm', 'bed_size', 'fan'], ...] = ()
    original_text: bool = False


class OwnedComparisonGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['owned_comparison'] = Field(
        description='Bound disclosed ads only; new discovery uses personal_comparison.')
    listing_ids: tuple[str, ...] = Field(default=(), max_length=3)
    requested_facets: tuple[Literal['air_conditioning', 'window', 'private_bathroom', 'room_area_sqm', 'bed_size', 'fan'], ...] = ()
    display_count: int = Field(default=3, strict=True, ge=1, le=3)
    comparison_count: int = Field(default=4, strict=True, ge=1, le=4)


class SourceBrowseGoalProposalV2(TaskGoalProposalV2):
    """Unqualified inventory examples, never personal comparison authority."""
    kind: Literal['source_browse']
    display_count: int = Field(default=3, strict=True, ge=1, le=3)


class ContactPreparationGoalProposalV2(TaskGoalProposalV2):
    """Source-free preparation is not listing scope or contact permission."""
    kind: Literal['contact_preparation']


class FactualGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['factual'] = Field(
        description='Source-free communication, including general terminology, saved-needs questions and distinguishing a user-supplied place from an actual tool observation. Do not also add listing explanation unless the user separately asks about disclosed advertisements. This goal grants no new search or preference-write authority.')
    modality: Literal['request', 'statement'] = Field(
        description='Current communication speech act, not the discussed proposition. A current question ABOUT a hypothetical budget is request, never hypothetical adoption. Reported/quoted/denied questions are not current requests.')
    place_query: str | None = Field(default=None, min_length=1, max_length=200,
        description='Explicit NEW public-place lookup only: exact name in current user text. Omit for definitions, existing evidence and hypotheticals. No housing search, routes or implicit campus/entrance.')


class JourneyGoalProposalV2(TaskGoalProposalV2):
    kind: Literal['journey']
    journey_detail: Literal['duration', 'itinerary']


CompactTaskGoalV2 = Annotated[NeedsGoalProposalV2 | PersonalGoalProposalV2 | SourceGoalProposalV2
    | OwnedComparisonGoalProposalV2 | FactualGoalProposalV2 | JourneyGoalProposalV2
    | ContactPreparationGoalProposalV2 | SourceBrowseGoalProposalV2, Field(discriminator='kind')]


class RentalTaskProposalV2(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal['rental-task-context-v2']
    goals: tuple[CompactTaskGoalV2, ...] = Field(min_length=1, max_length=8)
    control: Literal['unchanged', 'pause', 'resume'] = Field(default='unchanged',
        description='Durable discovery mode, not a reply-scoped restriction. Use unchanged for reading existing sources, no new I/O only this reply, or route-only defer/clear; the server separately enforces proved route restrictions without changing housing search mode. Pause/resume requires the exact complete current operative instruction; retain a neutral colon carrier, never clip it. Source quotes, hypotheticals and denied instructions grant no control.')
    control_quote: str | None = Field(default=None, min_length=1, max_length=500)
    control_occurrence: int | None = Field(default=None, strict=True, ge=0)


class RentalTaskContextV2(RentalTaskContext):
    """Server-bound canonical context; never the model's wire schema."""
    version: Literal['rental-task-context-v2']


class TaskProposalBindingError(ValueError):
    def __init__(self, code, *, path):
        super().__init__(code)
        self.code, self.path = code, path


def _bind_exact_occurrence(message, quote, occurrence, *, path):
    starts, offset = [], 0
    if not quote.strip():
        raise TaskProposalBindingError('TASK.EMPTY_PURPOSE_QUOTE', path=path)
    while (offset := message.find(quote, offset)) >= 0:
        starts.append(offset)
        offset += 1  # Overlapping exact occurrences are still distinct.
    if not starts:
        raise TaskProposalBindingError('TASK.PURPOSE_QUOTE_NOT_FOUND', path=path)
    if occurrence is None:
        if len(starts) != 1:
            raise TaskProposalBindingError('TASK.AMBIGUOUS_PURPOSE_OCCURRENCE', path=path)
        occurrence = 0
    if occurrence >= len(starts):
        raise TaskProposalBindingError('TASK.PURPOSE_OCCURRENCE_OUT_OF_RANGE', path=path)
    return starts[occurrence], starts[occurrence] + len(quote)


class BoundTaskControlV2(BaseModel):
    """Server-bound control occurrence, not independent execution authority."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    action: Literal['pause', 'resume']
    quote: str
    span: tuple[int, int]


def bind_task_control_v2(proposal: RentalTaskProposalV2, *, message):
    """Validate the control effect independently of source selectors/goals."""
    from api.domain.rental_goal_policy import current_resume_scope
    from api.domain.rental_selection import current_user_request_occurrence
    proposal = RentalTaskProposalV2.model_validate(proposal)
    if proposal.control == 'unchanged':
        if proposal.control_quote is not None or proposal.control_occurrence is not None:
            raise TaskProposalBindingError('TASK.UNEXPECTED_CONTROL_PROOF', path='task_context.control_quote')
        return None
    if proposal.control_quote is None:
        raise TaskProposalBindingError('TASK.CONTROL_NOT_GROUNDED', path='task_context.control_quote')
    span = _bind_exact_occurrence(message, proposal.control_quote, proposal.control_occurrence,
        path='task_context.control_quote')
    from api.domain.rental_followthrough import pause_control_occurrence
    occurrences = []
    if proposal.control == 'resume':
        for index, goal in enumerate(proposal.goals):
            try:
                location = _bind_exact_occurrence(message, goal.quote, goal.occurrence,
                    path=f'task_context.goals.{index}.quote')
            except TaskProposalBindingError:
                continue  # Invalid goals cannot supply a control conjunct.
            occurrences.append((goal, location))
    valid = (pause_control_occurrence(message, proposal.control_quote, span) if proposal.control == 'pause'
        else current_user_request_occurrence(message, proposal.control_quote, span, personal_execution=False)
            and current_resume_scope(message, proposal.control_quote, span, occurrences))
    if not valid:
        raise TaskProposalBindingError('TASK.CONTROL_NOT_CURRENT_USER_REQUEST', path='task_context.control_quote')
    return BoundTaskControlV2(action=proposal.control, quote=proposal.control_quote, span=span)


def bind_task_proposal_v2(proposal, *, message):
    """Exact current-message binding, not lexical intent or preference repair."""
    proposal = RentalTaskProposalV2.model_validate(proposal)
    from api.domain.rental_goal_policy import current_goal_occurrence
    goals = []
    for index, goal in enumerate(proposal.goals):
        path = f'task_context.goals.{index}.quote'
        span = _bind_exact_occurrence(message, goal.quote, goal.occurrence, path=path)
        if not current_goal_occurrence(message, goal, span):
            raise TaskProposalBindingError('TASK.PURPOSE_NOT_CURRENT_USER_REQUEST', path=path)
        goals.append(RentalTaskGoal(**goal.model_dump(exclude={'occurrence'}), span=span))
    control = bind_task_control_v2(proposal, message=message)
    return RentalTaskContextV2(version=proposal.version, goals=tuple(goals), control=proposal.control,
        control_quote=proposal.control_quote, control_span=control.span if control else None)


def source_quote_review_scopes(proposal, *, message):
    """Recovery eligibility ONLY; returned spans remain rejected proposals.

    A full original source-question atom must lie inside the exact rejected
    occurrence. Topic fragments, neighboring requests and a more favorable
    repeated occurrence cannot supply it. This never selects an accepted quote
    or grants a source read: the model must reauthor and ordinary binding reruns.
    """
    proposal = RentalTaskProposalV2.model_validate(proposal)
    if proposal.control != 'unchanged' or any(goal.kind not in {'source_inspection', 'explanation'}
            or goal.modality != 'request' for goal in proposal.goals):
        return None
    from api.domain.rental_followthrough import (
        current_response_occurrence,
        owned_task_request_scopes,
        valid_response_request_quote,
    )
    atoms = tuple(owned_task_request_scopes(message))
    spans, rejected = [], False
    for index, goal in enumerate(proposal.goals):
        try:
            span = _bind_exact_occurrence(message, goal.quote, goal.occurrence,
                path=f'task_context.goals.{index}.quote')
        except TaskProposalBindingError:
            return None
        spans.append(span)
        if current_response_occurrence(message, goal.quote, span) is not None:
            continue
        rejected = True
        if not any(span[0] <= start and start + len(text) <= span[1]
                and valid_response_request_quote(text, message, span=(start, start + len(text)))
                and current_response_occurrence(message, text, (start, start + len(text))) is not None
                for text, start in atoms):
            return None
    return tuple(spans) if rejected else None


def task_goal_id(state, goal):
    """Stable owned occurrence/subject identity, never a permission token."""
    value = {'version': 'rental-task-goal-v2', 'owner': state.owner_id, 'task': state.task_id,
        'message': state.message_id, 'epoch': state.epoch, 'kind': goal.kind,
        'quote': goal.quote, 'span': goal.span, 'listing_ids': sorted(goal.listing_ids),
        'facets': sorted(goal.requested_facets), 'original_text': goal.original_text,
        'journey_detail': goal.journey_detail}
    if goal.place_query is not None:
        value['place_query'] = goal.place_query
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _validate_purpose_structure(proposal, *, message, owned_ids):
    """Shared canonical shape checks, independent of goal execution policy."""
    if not 1 <= len(proposal.goals) <= 8:
        raise ValueError('TASK.INVALID_GOAL_COUNT')

    def exact(quote, span):
        return (isinstance(quote, str) and bool(quote.strip()) and span is not None
            and 0 <= span[0] < span[1] <= len(message) and message[slice(*span)] == quote)

    if proposal.control != 'unchanged' and not exact(proposal.control_quote, proposal.control_span):
        raise ValueError('TASK.CONTROL_NOT_GROUNDED')
    if proposal.control == 'resume':
        from api.domain.rental_followthrough import valid_resume_quote
        from api.domain.rental_goal_policy import current_resume_scope
        valid = (current_resume_scope(message, proposal.control_quote, proposal.control_span,
            ((goal, goal.span) for goal in proposal.goals)) if proposal.version == 'rental-task-context-v2'
            else valid_resume_quote(proposal.control_quote, message))
        if not valid:
            raise ValueError('TASK.CONTROL_NOT_CURRENT_USER_REQUEST')
    for goal in proposal.goals:
        if (goal.kind == 'journey') != (goal.journey_detail is not None):
            raise ValueError('TASK.JOURNEY_DETAIL_NOT_EXPLICIT')
        if (not exact(goal.quote, goal.span) or goal.modality not in {'request', 'statement'}
                or not 1 <= goal.display_count <= 3 or not 1 <= goal.comparison_count <= 4
                or goal.requested_count is not None and not 1 <= goal.requested_count <= 100):
            raise ValueError('TASK.UNACCEPTED_PURPOSE')
        if goal.kind in {'source_inspection', 'owned_comparison', 'explanation'}:
            if not set(goal.listing_ids) <= set(map(str, owned_ids)):
                raise ValueError('TASK.SOURCE_SCOPE_NOT_OWNED')
            if len(goal.listing_ids) > 3:
                raise ValueError('TASK.SOURCE_SCOPE_TOO_LARGE')
        elif goal.listing_ids and not set(goal.listing_ids) <= set(map(str, owned_ids)):
            raise ValueError('TASK.SOURCE_SCOPE_NOT_OBSERVED')


def _accept_purpose_v2(state, proposal, *, message, owned_ids, owned_context, source_scope_ids):
    if state.version != 'rental-task-checkpoint-v2':
        raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
    expected = {'owner_id': state.owner_id, 'task_id': state.task_id,
        'message_id': state.message_id, 'epoch': state.epoch}
    if owned_context != expected:
        raise ValueError('TASK.PURPOSE_CONTEXT_NOT_OWNED')
    proposal = RentalTaskContextV2.model_validate(proposal)
    from api.domain.rental_followthrough import pause_requires_existing_state
    if (proposal.control == 'pause' and not state.search_paused
            and pause_requires_existing_state(proposal.control_quote or '')):
        raise ValueError('TASK.PAUSE_MAINTENANCE_REQUIRES_EXISTING_STATE')
    _validate_purpose_structure(proposal, message=message, owned_ids=owned_ids)
    from api.domain.rental_selection import current_user_request_occurrence
    if proposal.control != 'unchanged' and not current_user_request_occurrence(
            message, proposal.control_quote, proposal.control_span, personal_execution=False):
        raise ValueError('TASK.CONTROL_NOT_CURRENT_USER_REQUEST')
    source_kinds = {'source_inspection', 'owned_comparison', 'explanation'}
    from api.domain.rental_goal_policy import current_goal_occurrence
    for goal in proposal.goals:
        if not current_goal_occurrence(message, goal, goal.span):
            raise ValueError('TASK.PURPOSE_NOT_CURRENT_USER_REQUEST')
        if (goal.kind in source_kinds and (source_scope_ids is None or not goal.listing_ids
                or not set(goal.listing_ids) <= set(map(str, source_scope_ids)))):
            raise ValueError('TASK.SOURCE_SELECTOR_NOT_BOUND')
    if state.accepted_control is not None and proposal.control == 'resume':
        raise ValueError('TASK.PAUSE_CANNOT_BE_REVOKED_BY_EXTENSION')
    prior = state.purpose
    if prior is not None:
        if not isinstance(prior, RentalTaskContextV2):
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        if proposal.control == 'resume' and (state.search_paused or prior.control == 'pause'):
            raise ValueError('TASK.PAUSE_CANNOT_BE_REVOKED_BY_EXTENSION')
        old_source = {key for g in prior.goals if g.kind in source_kinds for key in g.listing_ids}
        if old_source and any(g.kind == 'personal_comparison' for g in proposal.goals) and not any(g.kind == 'personal_comparison' for g in prior.goals):
            raise ValueError('TASK.SOURCE_SCOPE_CANNOT_BECOME_PERSONAL')
        if old_source and any(not set(g.listing_ids) <= old_source for g in proposal.goals if g.kind in source_kinds):
            raise ValueError('TASK.SOURCE_SCOPE_CANNOT_EXPAND')
        goals = list(prior.goals)
        for goal in proposal.goals:
            anchored = next((g for g in goals if (g.kind, g.quote, g.span) == (goal.kind, goal.quote, goal.span)), None)
            if anchored is not None:
                if (anchored.model_dump(exclude={'listing_ids', 'requested_facets', 'modality'})
                        != goal.model_dump(exclude={'listing_ids', 'requested_facets', 'modality'})
                        or set(anchored.listing_ids) != set(goal.listing_ids)
                        or set(anchored.requested_facets) != set(goal.requested_facets)):
                    raise ValueError('TASK.CONTRADICTORY_PURPOSE')
            else:
                goals.append(goal)
        if len(goals) > 8:
            raise ValueError('TASK.INVALID_GOAL_COUNT')
        # Omission cannot delete an earlier accepted control or goal.
        control = prior if proposal.control == 'unchanged' else proposal
        proposal = RentalTaskContextV2(version=proposal.version, goals=tuple(goals), control=control.control,
            control_quote=control.control_quote, control_span=control.control_span)
    accepted_ids = {task_goal_id(state, goal) for goal in proposal.goals}
    pending = tuple(item for item in state.unresolved_goal_obligations if task_goal_id(state, item.goal) not in accepted_ids)
    if state.purpose == proposal and pending == state.unresolved_goal_obligations:
        return state
    return state.model_copy(update={'purpose': proposal, 'unresolved_goal_obligations': pending, 'state_revision': state.state_revision + 1,
        'search_paused': proposal.control == 'pause' or state.search_paused and proposal.control != 'resume'})


class RentalWorkNode(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    node_id: str
    tool: str
    parameters_sha256: str
    tool_run_id: str | None = None
    status: Literal['reserved', 'succeeded', 'failed', 'in_doubt', 'invalidated'] = 'reserved'
    source_id: str | None = None
    goal_ids: tuple[str, ...] = ()


class RentalGoalCompletion(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    goal_index: int
    goal_id: str | None = None
    status: Literal['delivered', 'partial', 'blocked', 'unknown']
    missing: tuple[str, ...] = ()
    evidence_sources: tuple[str, ...] = ()


class UnresolvedTaskGoalObligation(BaseModel):
    """Already origin-bound intent, explicitly NOT source/execution authority."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    goal: RentalTaskGoal
    missing: tuple[Literal['TASK.SOURCE_SCOPE_NOT_BOUND'], ...] = Field(min_length=1, max_length=1)

    @model_validator(mode='after')
    def source_goal_only(self):
        if self.goal.kind not in {'source_inspection', 'owned_comparison', 'explanation'}:
            raise ValueError('TASK.INVALID_PENDING_SOURCE_GOAL')
        return self


class RentalTaskState(BaseModel):
    """Single run projection extending progressive plans, not a second needs DB.

    Accepted needs stay in UserTask; draft_patch and committed result references
    are serialized by the rental checkpoint adapter. Business state transitions
    are pure and replayable, while I/O and workflow leases stay in the platform.
    """
    model_config = ConfigDict(extra='forbid', frozen=True)
    version: Literal['rental-task-checkpoint-v1', 'rental-task-checkpoint-v2'] = 'rental-task-checkpoint-v1'
    owner_id: str
    task_id: str
    run_id: str
    message_id: str
    epoch: int
    base_revision: int
    state_revision: int = 0
    purpose: Annotated[RentalTaskContext | RentalTaskContextV2, Field(discriminator="version")] | None = None
    search_paused: bool = False
    nodes: tuple[RentalWorkNode, ...] = ()
    proposed_actions: tuple[dict, ...] = Field(default=(), max_length=32)
    execution_blockers: tuple[str, ...] = Field(default=(), max_length=32)
    model_calls: int = 0
    model_inflight: bool = False
    factual_review_attempted: bool = False
    total_tokens: int = 0
    model_call_limit: int | None = None
    token_limit: int | None = None
    accepted_control: BoundTaskControlV2 | None = None
    model_token_reservation: int = Field(default=0, ge=0)
    unresolved_goal_obligations: tuple[UnresolvedTaskGoalObligation, ...] = Field(default=(), max_length=8)
    continued_work: tuple[OwnedGoalContinuationRef, ...] = Field(default=(), max_length=8)
    completion: tuple[RentalGoalCompletion, ...] = ()
    coverage: ComparisonCoverage | None = None
    update_obligation: CurrentUpdateObligation | None = None
    progressive: ProgressiveRentalPlan | None = None

    @property
    def primary_listing_ids(self):
        return self.coverage.listing_ids if self.coverage else ()

    @property
    def attempted_listing_ids(self):
        return self.coverage.attempted_ids if self.coverage else ()

    @property
    def excluded_listing_ids(self):
        return self.coverage.excluded_ids if self.coverage else ()

    def accept_purpose(self, proposal, *, message, owned_ids, owned_context=None, source_scope_ids=None):
        version = proposal.get('version') if isinstance(proposal, dict) else getattr(proposal, 'version', None)
        if version == 'rental-task-context-v2':
            return _accept_purpose_v2(self, proposal, message=message, owned_ids=owned_ids,
                owned_context=owned_context, source_scope_ids=source_scope_ids)
        if self.version != 'rental-task-checkpoint-v1':
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        proposal = RentalTaskContext.model_validate(proposal)
        _validate_purpose_structure(proposal, message=message, owned_ids=owned_ids)
        for goal in proposal.goals:
            if goal.kind in {'contact_preparation', 'source_browse'}:
                raise ValueError('TASK.UNACCEPTED_PURPOSE')
            if goal.kind in {'personal_comparison', 'needs', 'journey'}:
                from api.domain.rental_selection import current_user_request_occurrence
                if not current_user_request_occurrence(message, goal.quote, goal.span,
                        personal_execution=goal.kind == 'personal_comparison'):
                    raise ValueError('TASK.PURPOSE_NOT_CURRENT_USER_REQUEST')
        if self.purpose is not None and self.purpose != proposal:
            raise ValueError('TASK.CONTRADICTORY_PURPOSE')
        return self.model_copy(update={'purpose': proposal,
            'search_paused': (proposal.control == 'pause' or self.search_paused and proposal.control != 'resume'),
            'state_revision': self.state_revision + int(self.purpose is None)})

    @model_validator(mode='after')
    def checkpoint_protocol_matches(self):
        if self.accepted_control is not None and (self.accepted_control.action != 'pause' or not self.search_paused):
            raise ValueError('TASK.INVALID_ACCEPTED_PAUSE_STATE')
        if self.version == 'rental-task-checkpoint-v1' and (self.accepted_control is not None or self.unresolved_goal_obligations or self.continued_work or self.model_token_reservation):
            raise ValueError('TASK.V2_WORK_IN_LEGACY_CHECKPOINT')
        expected = 'rental-task-context-v2' if self.version == 'rental-task-checkpoint-v2' else 'rental-task-context-v1'
        if self.purpose is not None and self.purpose.version != expected:
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        if self.version == 'rental-task-checkpoint-v1' and (self.proposed_actions or self.execution_blockers):
            raise ValueError('TASK.V2_WORK_IN_LEGACY_CHECKPOINT')
        return self

    def request_actions(self, calls):
        if self.version != 'rental-task-checkpoint-v2':
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        from api.domain.conversation_agent import ToolCall
        adapter = TypeAdapter(ToolCall)
        actions = list(self.proposed_actions)
        for call in calls:
            value = adapter.validate_python(call).model_dump(mode='json')
            value = json.loads(json.dumps(value))  # detach caller-owned data
            if value not in actions:
                actions.append(value)
        if len(actions) > 32:
            raise ValueError('TASK.TOO_MANY_ACTION_PROPOSALS')
        if tuple(actions) == self.proposed_actions:
            return self
        return self.model_copy(update={'proposed_actions': tuple(actions), 'state_revision': self.state_revision + 1})

    def request_unresolved_source_goals(self, goals, *, message, owned_context):
        if self.version != 'rental-task-checkpoint-v2':
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        expected = {key: getattr(self, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')}
        if owned_context != expected:
            raise ValueError('TASK.PURPOSE_CONTEXT_NOT_OWNED')
        from api.domain.rental_selection import current_user_request_occurrence
        pending = list(self.unresolved_goal_obligations)
        for goal in goals:
            goal = RentalTaskGoal.model_validate(goal)
            from api.domain.rental_followthrough import current_response_occurrence
            current = (current_response_occurrence(message, goal.quote, goal.span) is not None
                if goal.kind in {'explanation', 'source_inspection'} else current_user_request_occurrence(
                    message, goal.quote, goal.span, personal_execution=False))
            if not current:
                raise ValueError('TASK.PURPOSE_NOT_CURRENT_USER_REQUEST')
            entry = UnresolvedTaskGoalObligation(goal=goal, missing=('TASK.SOURCE_SCOPE_NOT_BOUND',))
            if not any(task_goal_id(self, entry.goal) == task_goal_id(self, item.goal) for item in pending):
                pending.append(entry)
        if len(pending) > 8:
            raise ValueError('TASK.INVALID_GOAL_COUNT')
        return self.model_copy(update={'unresolved_goal_obligations': tuple(pending),
            'state_revision': self.state_revision + int(tuple(pending) != self.unresolved_goal_obligations)})

    def accept_control(self, control, *, message, owned_context):
        """Only independently valid STOP survives unrelated goal rejection.

        A resume still requires a fully accepted purpose and cannot use this
        partial-control path. No read/search/route permission is created here.
        """
        if self.version != 'rental-task-checkpoint-v2':
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        expected = {key: getattr(self, key) for key in ('owner_id', 'task_id', 'message_id', 'epoch')}
        if owned_context != expected:
            raise ValueError('TASK.PURPOSE_CONTEXT_NOT_OWNED')
        control = BoundTaskControlV2.model_validate(control)
        if control.action != 'pause':
            raise ValueError('TASK.PARTIAL_RESUME_NOT_AUTHORIZED')
        from api.domain.rental_followthrough import pause_control_occurrence
        if not pause_control_occurrence(message, control.quote, control.span):
            raise ValueError('TASK.CONTROL_NOT_CURRENT_USER_REQUEST')
        from api.domain.rental_followthrough import pause_requires_existing_state
        if not self.search_paused and pause_requires_existing_state(control.quote):
            raise ValueError('TASK.PAUSE_MAINTENANCE_REQUIRES_EXISTING_STATE')
        if self.accepted_control == control and self.search_paused:
            return self
        return self.model_copy(update={'accepted_control': control, 'search_paused': True,
            'state_revision': self.state_revision + 1})

    def authorizes_requirement_action(self, call):
        """Read only server canonical actions, not arbitrary JSON/targets.

        The writer-preflighted action is registered by the lifecycle in the
        same accepted-model transaction. Pending targets alone grant nothing.
        """
        if self.version != 'rental-task-checkpoint-v2':
            return False
        from api.domain.rental_need_changes import UpdatePreferences
        if not isinstance(call, UpdatePreferences):
            return False
        if self.purpose is None and (not self.unresolved_goal_obligations
                or call.reset_search or call.recover_source_message_id):
            return False
        if not self.update_obligation or self.update_obligation.source_message_id != self.message_id:
            return False
        return call.model_dump(mode='json') in self.proposed_actions

    def set_execution_blockers(self, codes):
        if self.version != 'rental-task-checkpoint-v2':
            raise ValueError('TASK.PROTOCOL_CONTEXT_MISMATCH')
        codes = tuple(dict.fromkeys(codes))
        if len(codes) > 32 or any(not isinstance(c, str) or not c or len(c) > 160 for c in codes):
            raise ValueError('TASK.INVALID_EXECUTION_BLOCKERS')
        if codes == self.execution_blockers:
            return self
        return self.model_copy(update={'execution_blockers': codes, 'state_revision': self.state_revision + 1})

    def reserve_model(self, *, token_reservation=0):
        if type(token_reservation) is not int or token_reservation < 0:
            raise ValueError('TASK.INVALID_MODEL_TOKEN_RESERVATION')
        if self.version == 'rental-task-checkpoint-v2' and self.token_limit is not None and self.total_tokens + token_reservation > self.token_limit:
            raise ValueError('TASK.MODEL_INPUT_BUDGET_EXHAUSTED')
        if self.model_inflight:
            raise ValueError('TASK.MODEL_RESERVATION_OUTCOME_UNKNOWN')
        return self.model_copy(update={'model_calls': self.model_calls + 1,
            'model_inflight': True, 'model_token_reservation': token_reservation,
            'state_revision': self.state_revision + 1})

    def request_update_targets(self, targets):
        """Typed proposed work is pending before any parameter/permission I/O.

        This does not adopt a value or authorize a preference write. Only the
        existing validated result observer can discharge these targets.
        """
        if not targets:
            return self
        obligation = self.update_obligation or CurrentUpdateObligation(source_message_id=self.message_id)
        return self.model_copy(update={'update_obligation': obligation.reject(targets),
            'state_revision': self.state_revision + 1})

    def observe_node(self, node):
        node = RentalWorkNode.model_validate(node)
        prior = next((item for item in self.nodes if item.node_id == node.node_id), None)
        if prior and prior.status == 'succeeded' and prior != node:
            link_only = (self.version == 'rental-task-checkpoint-v2'
                and prior.model_dump(exclude={'goal_ids'}) == node.model_dump(exclude={'goal_ids'})
                and set(prior.goal_ids) <= set(node.goal_ids))
            if not link_only:
                raise ValueError('TASK.COMMITTED_RESULT_CANNOT_BE_REPLACED')
        nodes = tuple(item for item in self.nodes if item.node_id != node.node_id) + (node,)
        return self.model_copy(update={'nodes': nodes, 'state_revision': self.state_revision + int(prior != node)})
