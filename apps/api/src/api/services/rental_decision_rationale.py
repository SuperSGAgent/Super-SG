"""Rental decision explanations from the same admitted evidence as delivery.

No candidate selection, new facts, preference extraction or external work occurs
here. An explained retained option is not an optimality/nearest-room claim.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from api.domain.preferences import PreferenceField as F
from api.domain.rental_portfolio_selection import objective_for_state
from api.domain.rental_progressive import MaterialQuestion


@dataclass(frozen=True)
class DecisionRationale:
    text: str
    question: MaterialQuestion | None = None
    covered_topics: tuple[str, ...] = ()
    quotations: tuple = ()


@dataclass(frozen=True)
class QuestionOccurrence:
    question: MaterialQuestion
    reply_start: int
    reply_end: int
    final_reply_sha256: str

    def delivered_in(self, reply: str) -> bool:
        return (hashlib.sha256(reply.encode()).hexdigest() == self.final_reply_sha256
            and reply[self.reply_start:self.reply_end] == self.question.text)


def _same_scenario(routes):
    if not routes or any(route is None for route in routes):
        return False
    first = routes[0].observation
    route = first.get('route', {})
    destination = first.get('destination_reference', {})
    if not (route.get('mode') and route.get('travel_at') and destination.get('label')
            and any(destination.get(k) for k in ('address', 'postal_code', 'latitude', 'longitude', 'coordinates', 'place_id'))):
        return False
    return all(item.observation.get('route', {}).get('mode') == route['mode']
        and item.observation.get('route', {}).get('travel_at') == route['travel_at']
        and item.observation.get('destination_reference') == destination
        and item.observation.get('measurement_scope') == first.get('measurement_scope')
        for item in routes)


def decision_rationale(entries, *, portfolio, source_pending, tools, chinese=True):
    """`portfolio` contains ALL currently observed/admitted source-route entries.

    `source_pending` counts current exposed non-excluded rows, never hidden
    catalog records. They cannot be promoted to alternatives by this renderer.
    """
    if not entries:
        return DecisionRationale('')
    values = {v.field: v.value for v in tools.state.values}
    objective = objective_for_state(tools.state, count=len(entries))
    near = objective.priority == 'commute'
    prefix = ('先保留这几套：' if len(entries) > 1 else '先保留这一套：') if chinese else 'I would retain these options for now: '
    text = ('租金符合你目前的人数和预算。' if chinese else
        'The advertised rent fits your occupancy and budget. ')
    if objective.budget_target is not None:
        text = ('按你的目标预算比较价格与已核实的房间条件；超过目标的选择会单独说明价差，未替你提高预算。'
            if chinese else 'Compare the target budget with evidenced room conditions; '
            'premiums are disclosed separately and your budget has not been increased. ')
    covered_topics, quotations = [], []
    from api.services.rental_source_quotation import diagnostic_occurrences
    if len(entries) == 1:
        # A passed source-local condition plus the accepted need supports a
        # concrete reason. Never turn a generic eligibility label into a claim
        # of a room feature, or repeat numeric source text outside its binding.
        reasons = {
            'landlord_resident': (values.get(F.LANDLORD_RESIDENT_ACCEPTED) is False,
                '不与屋主同住', 'not living with the owner'),
            'cooking': (values.get(F.COOKING_REQUIRED) is True,
                '需要做饭', 'needing to cook'),
        }
        from api.domain.rental_claim_projection import project_rental_claims
        material = project_rental_claims(entries[0][0], entries[0][1])
        for condition in material.validated_pass_terms:
            reason = reasons.get(condition.topic)
            source_text = f'{entries[0][0].title or ""}\n{entries[0][0].description or ""}'
            if (not reason or not reason[0]
                    or not condition.quote or len(condition.quote) > 80
                    or condition.quote not in source_text
                    or re.search(r'\d', condition.quote) or condition.topic in covered_topics):
                continue
            fragment = (f'广告写“{condition.quote}”，对应你{reason[1]}的要求。' if chinese else
                f'The ad says “{condition.quote}”, which addresses your preference for {reason[2]}. ')
            quotations.extend(diagnostic_occurrences(fragment, entries[0][0], entries[0][2],
                (condition,), len(prefix) + len(text)))
            text += fragment
            covered_topics.append(condition.topic)
    text += objective_explanation(tools.state, chinese=chinese)
    if len(portfolio) == 1:
        if portfolio[0][4] is not None:
            text += ('不过还没有另一套报价和行程都核实好的选择作对照，暂时不能说它最近或最好。' if chinese else
                'There is not yet another option with verified applicable rent and travel to compare, so I cannot call this closest or best. ')
        else:
            text += ('还缺另一套可对照的选择，通勤也未核实，先不判断哪套最好。' if chinese else
                'There is not yet another evidenced option to compare and the commute is unverified, so I cannot say which is best. ')
    elif len(entries) == 1:
        text += ('这次只列了其中一套；还应和其他已核实的选择一起比，才能判断更值得看哪套。' if chinese else
            'This answer shows one option; compare it with the other evidenced choices before deciding which to view. ')
    if near and len(entries) > 1 and _same_scenario([entry[4] for entry in entries]):
        routes = [entry[4] for entry in entries]
        minimum = min(route.minutes for route in routes)
        winners = [i+1 for i, route in enumerate(routes) if route.minutes == minimum]
        if len(winners) == 1:
            goal = ('更贴近你近校优先的想法' if values.get(F.PRIORITY) == 'commute'
                and F.DESTINATION_SCHOOL in values else '更符合当前参考通勤排序目标')
            text += (f'按同一出发时间和目的地参考点比较，第{winners[0]}项行程较短，{goal}。' if chinese else
                f'For the same departure time and destination reference, option {winners[0]} has the shorter journey, aligned with the current reference-commute objective. ')
    if source_pending:
        text += ('下一步先核实其他线索的报价、限制和行程；资料没写清不等于房间更差。' if chinese else
            'Next, check the other leads’ prices, restrictions and journeys; missing details do not mean a poorer room. ')
    # An optional tolerance question is material only when a commute-first
    # choice has no same-scenario comparison and no stated/declined tolerance.
    question = None
    from api.domain.rental_followthrough import (
        material_question_request_goal,
        rationale_request_goal,
    )
    requested_next = (rationale_request_goal(tools.message) is not None
        and material_question_request_goal(tools.message) is not None)
    if near and (requested_next or all(entry[4] for entry in entries) and (
            len(portfolio) == 1 or not _same_scenario([entry[4] for entry in portfolio]))):
        question = rationale_material_question(tools,
            candidate_ids=tuple(str(entry[0].listing_id) for entry in entries),
            source_references=tuple(entry[4].source for entry in entries if entry[4]),
            chinese=chinese)
    text += material_question_completion_note(tools, question=question, chinese=chinese)
    return DecisionRationale(prefix+text, question, tuple(covered_topics), tuple(quotations))


def commute_tolerance_question(tools, *, candidate_ids=(), source_references=(), chinese=True):
    """Current user preference only, never a question about missing ad facts.

    Shared by normal source advice and owned historical rationale/recovery.
    Historical facts supply context, not authority to repeat a known answer or
    revive a declined preference. No draft or advertisement instruction is read.
    """
    values = {v.field: v.value for v in tools.state.values}
    objective = objective_for_state(tools.state, count=1)
    if objective.priority != 'commute' or not objective.require_measured:
        return None
    acknowledged = tools.state.consultation.acknowledgements
    asked_fields = {q.field for q in tools.state.consultation.question_history}
    if (F.COMMUTE_MAX_MINUTES in values or F.COMMUTE_MAX_MINUTES in asked_fields
            or any(a.field == F.COMMUTE_MAX_MINUTES for a in acknowledged)):
        return None
    signature = hashlib.sha256(json.dumps({'version':'rental-rationale-v1', 'topic':'commute_tolerance',
        'destinations':sorted((v.field.value, str(v.value)) for v in tools.state.values
            if v.field in {F.DESTINATION_SCHOOL,F.DESTINATION_WORKPLACE,F.DESTINATION_FREQUENT})},
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if signature in getattr(tools, 'progressive_question_history', ()):
        return None
    continuation = ('仍按近校优先' if values.get(F.PRIORITY) == 'commute'
        and F.DESTINATION_SCHOOL in values else '继续先比较目的地参考行程')
    return MaterialQuestion(topic='commute_tolerance', signature=signature,
        text=(f'为了继续筛选，你大致能接受多长的参考通勤？也可以先不设时间上限，{continuation}。' if chinese else
            'To narrow the options, what reference commute range would work for you? You can leave the time limit open and continue comparing reference journeys to your destination.'),
        candidate_ids=candidate_ids, source_references=source_references)


def objective_explanation(state, *, chinese=True):
    """Explain the exact automatic objective without inventing user priority."""
    objective = objective_for_state(state, count=1)
    values = {value.field: value.value for value in state.values}
    if objective.budget_target is not None and not objective.explicit_priority:
        return ('目标预算不是最高价；综合比较价格差和有依据的房间优势，预算内选项保留作参考。'
            if chinese else 'The target is not a ceiling: weigh the premium against evidenced room benefits '
            'and retain a within-target reference. ')
    if objective.priority == 'commute':
        if objective.explicit_priority and values.get(F.PRIORITY) == 'commute':
            focus = '近校' if F.DESTINATION_SCHOOL in values else '通勤便利'
            return (f'你最在意{focus}，重点比较参考通勤，不按便宜优先。' if chinese else
                'Since you prioritized the commute, compare reference journeys, not just the rent. ')
        return ('已有目的地，先比较同一场景的参考行程，不只按租金排序。' if chinese else
            'With a destination specified, compare same-scenario reference journeys first, not just rent. ')
    if objective.priority == 'price':
        return ('你想省钱，可以优先比较这些符合条件的报价。' if chinese else
            'As saving money is your explicit priority, compare these compatible prices first. ')
    if objective.priority == 'comfort':
        return ('你更在意住得舒服，重点比较广告写明的房间条件；贵不一定更好。' if chinese else
            'As comfort matters more to you, compare advertised room features; a higher rent is not necessarily better. ')
    return ('再结合通勤和房间条件取舍，不必为了用满预算而选贵的。' if chinese else
        'Weigh the commute and room features too; there is no need to spend the whole budget. ')


def rationale_material_question(tools, *, candidate_ids=(), source_references=(), chinese=True):
    """One current useful user question, not a repeated history prompt.

    An ordinary reason question does not authorize a sequence of new preference
    questions. A user explicitly requesting the next useful question can instead
    narrow an unanswered travel scenario after tolerance was already addressed.
    """
    question = commute_tolerance_question(tools, candidate_ids=candidate_ids,
        source_references=source_references, chinese=chinese)
    if question is not None:
        return question
    from api.domain.rental_followthrough import (
        material_question_request_goal,
        rationale_request_goal,
    )
    if rationale_request_goal(tools.message) is None or material_question_request_goal(tools.message) is None:
        return None
    objective = objective_for_state(tools.state, count=1)
    if objective.priority != 'commute' or not objective.require_measured:
        return None
    fields = {F.COMMUTE_TIME_WINDOW, F.COMMUTE_RECURRING_SCHEDULE}
    consultation = tools.state.consultation
    if (any(value.field in fields for value in tools.state.values)
            or any(question.field in fields for question in consultation.question_history)
            or any(ack.field in fields for ack in consultation.acknowledgements)
            or any(item.field in fields for item in tools.state.pending_clarifications)):
        return None
    destinations = sorted((value.field.value, str(value.value)) for value in tools.state.values
        if value.field in {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT})
    signature = hashlib.sha256(json.dumps({'version': 'rental-rationale-v1',
        'topic': 'commute_travel_window', 'destinations': destinations},
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if signature in getattr(tools, 'progressive_question_history', ()):
        return None
    return MaterialQuestion(topic='commute_travel_window', signature=signature,
        text=('为了让后续比较更贴合日常安排，你通常希望在什么时段到达目的地？也可以先不确定。' if chinese else
            'To make the next comparison fit your routine, what time window would you usually want to arrive at your destination? You can leave this undecided.'),
        candidate_ids=candidate_ids, source_references=source_references)


def material_question_completion_note(tools, *, question, chinese=True):
    """Explicit next-question requests receive a truthful bounded closure too."""
    from api.domain.rental_followthrough import (
        material_question_request_goal,
        rationale_request_goal,
    )
    if (question is not None or rationale_request_goal(tools.message) is None
            or material_question_request_goal(tools.message) is None):
        return ''
    return ('这一轮没有另一个尚未问过、适合让你补充的筛选偏好问题，不重复追问。本轮按现有已确认条件解释比较，广告未知事实仍需核对来源。' if chinese else
        'There is no further unasked preference question supported for this turn, so I will not repeat one. This comparison uses the confirmed requirements; unknown advertisement facts still require source checks. ')
