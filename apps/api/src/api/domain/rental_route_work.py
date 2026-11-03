"""Restriction-only route work projection; never a goal or preference writer.

Historical authority is consumed only from the complete same-owned-epoch report
sequence loaded by run_task_turn, never ConversationTools' recent-dialogue cache.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class RouteControl:
    action: str
    turn_only: bool
    span: tuple[int, int]


def route_control_shape(clause):
    """Target/polarity syntax only. Callers must prove the original owner."""
    text = clause.strip().rstrip('。.!！')
    lead = r'(?:(?:但|但是|也|还是|仍然|仍|请|麻烦|我|我们|先|暂时|现在|目前|这轮|本轮|这次回复|这次|这个回答)\s*)*'
    route = r'(?:交通(?:时间|路线)?|通勤(?:时间|路线)?|路线(?:查询)?)'
    action = r'(?:算|计算|测|测算|查|查询|核查|规划)'
    negative = r'(?:不|不要|不(?:用|必|需(?:要)?|须)|无(?:需|须)|别)(?:再|继续|重新|开始)?'
    hold = (lead + r'(?:(?:暂停|停止|停下)' + route + r'|'
        + negative + action + route + r'|' + route + lead + negative + action + r')')
    clear = (lead + r'(?:(?:恢复|继续|开始)(?:' + action + r')?' + route
        + r'|(?:可以|允许)(?:恢复|继续|开始)?' + action + route
        + r'|解除' + route + r'暂停|恢复路线比较)')
    if re.fullmatch(hold, text):
        return 'hold'
    if re.fullmatch(clear, text):
        return 'clear'
    return None


def route_controls(report):
    from api.domain.rental_directive_envelope import directive_envelopes
    from api.domain.rental_followthrough import (
        _communication_disclaimer,
        nonactual_request_scope,
    )
    from api.domain.rental_selection import (
        affirmative_request_clauses,
        current_user_request_occurrence,
    )
    envelopes = tuple(directive_envelopes(report))
    for clause, offset in affirmative_request_clauses(report):
        quote = clause.strip()
        start = offset + len(clause) - len(clause.lstrip())
        span = (start, start + len(quote))
        action = route_control_shape(quote)
        if (action is None or nonactual_request_scope(quote)
                or re.search(r'以前|之前|曾经|昨天|明天|以后|下周|下个月', quote)
                or _communication_disclaimer(report, span)
                or not current_user_request_occurrence(report, quote, span, personal_execution=False)
                or any(not e.operative and e.governed_span[0] < span[1]
                    and span[0] < e.governed_span[1] for e in envelopes)):
            continue
        left = max((report.rfind(p, 0, start) for p in '。；;.!！?？\n'), default=-1) + 1
        # Lifetime belongs to an operative modifier, not the same spelling in
        # a quoted/negated earlier discussion. The closed hold itself already
        # passed provenance. An earlier scope must be an independently owned
        # current limited response request (e.g. 本轮只核对已有广告来源).
        turn_modifier = r'(?:本轮|这轮|这次回复|这次|这个回答)'
        turn_only = bool(re.search(turn_modifier, quote))
        if not turn_only:
            limited_read = (turn_modifier + r'\s*(?:只|仅)(?:查看|读取|核对|看|读)'
                r'(?:已有|现有|刚才(?:的)?)?(?:第[一二两三四五六七八九十0-9]+(?:套|条))?'
                r'(?:房源|广告|原文)(?:来源|原文|文字)?')
            # Only the adjacent complete limited read owns this lifetime;
            # unknown intervening clauses cannot be silently discarded.
            for context in tuple(re.finditer(r'[^，,]+', report[left:span[0]]))[-1:]:
                raw = context.group()
                text = raw.strip()
                low = left + context.start() + len(raw) - len(raw.lstrip())
                from api.domain.rental_followthrough import current_turn_discovery_hold
                if ((re.fullmatch(limited_read, text) or current_turn_discovery_hold(text))
                        and current_user_request_occurrence(report, text,
                            (low, low + len(text)), personal_execution=False)):
                    turn_only = True
                    break
        yield RouteControl(action, turn_only, span)


@dataclass(frozen=True)
class RouteWorkPolicy:
    work_allowed: bool = True
    delivery_needs_route: bool = True
    hard_requirement_unverified: bool = False
    deferred: bool = False


def route_work_policy(tools):
    if getattr(tools, 'task_protocol', None) != 'rental-task-context-v2':
        # Compatibility entrypoints have no durable proof-chain authority. Still
        # honor a restrictive current request at the actual I/O boundary; never
        # borrow bounded history or clear their existing global control.
        deferred = any(p.action == 'hold' for p in route_controls(getattr(tools, 'message', '')))
        return RouteWorkPolicy(work_allowed=not deferred, delivery_needs_route=not deferred,
            deferred=deferred)
    state = getattr(tools, 'task_state', None)
    if (state is None or state.owner_id != str(tools.user_id) or state.task_id != str(tools.task_id)
            or state.message_id != tools.message_id or state.epoch != tools.context_epoch_start_turn):
        raise ValueError('ROUTE.CONTROL_OWNED_CONTEXT_REQUIRED')
    # Only run_task_turn's full ordered same-task epoch load may persist a hold.
    reports = getattr(tools, 'route_control_reports', (tools.message,))
    if getattr(tools, 'context_reset', False):
        reports = (tools.message,)
    if not isinstance(reports, tuple) or not reports or reports[-1] != tools.message:
        raise ValueError('ROUTE.CONTROL_REPORT_SEQUENCE_REQUIRED')
    held = False
    current_hold = None
    for index, report in enumerate(reports):
        proofs = tuple(route_controls(report))
        holds = tuple(p for p in proofs if p.action == 'hold')
        # A same-message competing permission cannot revoke an owned STOP.
        for proof in holds or proofs:
            if proof.turn_only:
                if index == len(reports) - 1:
                    current_hold = proof.action == 'hold'
            else:
                held = proof.action == 'hold'
                if index == len(reports) - 1:
                    current_hold = None
    deferred = held if current_hold is None else current_hold
    hard = deferred and any(v.field.value == 'commute.max_minutes' and v.strength == 'hard'
        for v in tools.state.values)
    return RouteWorkPolicy(work_allowed=not deferred and not state.search_paused, delivery_needs_route=not deferred,
        hard_requirement_unverified=hard, deferred=deferred)
