"""Business completion checks shared by previews, final answers and recovery."""
from api.domain.preferences import PreferenceField as F
from api.domain.rental_readiness import intake_reply, rental_readiness

DESTINATIONS = {F.DESTINATION_SCHOOL, F.DESTINATION_WORKPLACE, F.DESTINATION_FREQUENT}


def readiness(tools):
    return rental_readiness(tools.state, tools.message)


def destination_lookup_applies(state, query):
    from api.domain.campus_references import campus_query
    from api.services.dynamic_places import compatible_expansion
    registered = campus_query(query)
    return any(v.field in DESTINATIONS and (v.value == query or
        (registered is not None and campus_query(str(v.value)) == registered)
        or compatible_expansion(str(v.value), query)) for v in state.values)


def intake_answer(tools):
    from api.domain.conversation_agent import AgentStep
    return AgentStep(action="answer", intent="ask", reply=intake_reply(
        readiness(tools), chinese=any("\u3400" <= c <= "\u9fff" for c in tools.message)))


def completion_gap(answer, tools):
    """Unknown results are not contradictions, but unchecked is not completed work."""
    if not answer.listing_ids or getattr(tools, "search_is_partial", False):
        return None  # Owned old-source consultation is not a new match.
    policy = readiness(tools)
    if policy.explicit_browsing:
        return None
    if not policy.ready:
        return "RENTAL.INTAKE_REQUIRED"
    if not any(v.field in DESTINATIONS for v in tools.state.values):
        return None
    locality = getattr(tools, "search_locality", None)
    if locality is None or not locality.reference_address:
        return "RENTAL.DESTINATION_UNRESOLVED"
    from api.services.selection_commutes import selected_commute_coverage
    coverage = selected_commute_coverage(answer, tools)
    if any(v == "unchecked" for v in coverage.values()):
        return "RENTAL.SELECTED_COMMUTE_NOT_ATTEMPTED"
    if not any(v in {"measured_property_route", "measured_reference_route"} for v in coverage.values()):
        return "RENTAL.SELECTED_COMMUTE_UNAVAILABLE"
    return None


def blocked_answer(tools, reason):
    """No unmeasured house push, invented route or claim that no stock exists."""
    from api.domain.conversation_agent import AgentStep
    chinese = any("\u3400" <= c <= "\u9fff" for c in tools.message)
    if reason == "RENTAL.INTAKE_REQUIRED":
        return intake_answer(tools)
    if reason == "RENTAL.DESTINATION_UNRESOLVED":
        reply = ("这次还没定位到你上课或上班的地点，所以暂时不能判断哪些房源通勤方便，也不会先拿其他地区的广告当作合适推荐。这不代表没有房源。你可以补充地点的英文名称或附近车站，不需要具体楼栋。"
            if chinese else "I could not resolve the destination, so I cannot yet compare convenient commutes or recommend suitable homes. This does not mean there are no listings. An English place name or nearby station is enough; an exact building is not required.")
    elif reason == "RENTAL.SELECTED_COMMUTE_UNAVAILABLE":
        auth_failed = any(o.get("reason") == "ROUTE.PROVIDER_AUTHENTICATION_FAILED"
            for o in tools.observations.values())
        reply = (("路线服务的认证这次失效了，暂时无法核实上学或上班通勤。" if auth_failed else
            "路线服务这次没有返回可用行程，暂时无法核实上学或上班通勤。") +
            "你的找房条件已保留，但这次还没完成比较，不会把这些未测得通勤的广告当作合适推荐。这不代表没有房源。"
            if chinese else "The route service did not return usable journeys. Your requirements are retained, but the commute comparison is incomplete; these unmeasured ads are not suitable recommendations or evidence that no listings exist.")
    else:
        reply = ("房源线索已经找到，但这次还没完成它们到目的地的通勤比较，暂时不能据此推荐哪套更合适。你的条件没有因此放宽；继续时需要先补上这一步。"
            if chinese else "I found listing leads, but their commutes have not been compared yet, so I cannot recommend which is more suitable. Your requirements have not been relaxed; that comparison is the next unfinished step.")
    return AgentStep(action="answer", intent="advise", reply=reply)
