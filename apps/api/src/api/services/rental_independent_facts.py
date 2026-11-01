"""Bounded positive facts independent of an unapplied housing proposal.

Only registered entity identity and currently observed provider references are
rendered. This does not interpret, adopt or repair any renter requirement.
"""
import re
from datetime import UTC, datetime

from pydantic import ValidationError

from api.domain.conversation_agent import AgentStep, source_clauses
from api.domain.conversation_language import chinese_response
from api.domain.location_catalog import place_key, registered_area
from api.domain.rental_followthrough import (
    explicit_no_requirement_update,
    rental_search_control,
    valid_response_request_quote,
)
from api.domain.requirement_semantics import is_place_location_query
from api.enrichment.domain import AddressResolution
from api.services.location_references import StationReferenceLookup


def response_only_scope(tools):
    """Every owned clause is a response speech act or a no-edit control.

    An unrelated lookup is not this proof. Any actual declarative need clause
    keeps a rejected business update pending, including in mixed-goal turns.
    """
    clauses = source_clauses(tools.message)
    return bool(clauses) and all(valid_response_request_quote(clause, tools.message)
        or explicit_no_requirement_update(clause) or rental_search_control(clause) == 'pause'
        for clause in clauses)


def independent_factual_answer(tools):
    chinese = chinese_response(tools)
    facts, citations = [], []
    clauses = tuple(clause for clause in source_clauses(tools.message)
        if valid_response_request_quote(clause, tools.message))
    for clause in clauses:
        # The closed question grammar selects only an exact registered entity;
        # a longer campus/address string cannot inherit an alias by substring.
        match = re.fullmatch(r'\s*(?:(?:另|顺便|順便|先)?(?:请|請|想)?问(?:一下)?\s*)?'
            r'(.+?)\s*(?:是什么(?:学校|學校|机构|地方|意思)?|是什麼(?:學校|机构|地方|意思)?)\s*[?？]?\s*', clause)
        if match is None:
            match = re.fullmatch(r'\s*what\s+is\s+(.+?)\s*\??\s*', clause, re.IGNORECASE)
        if match is None:
            continue
        entity = match.group(1).strip()
        definition = registered_area(entity)
        if definition is None:
            continue
        aliases = tuple(alias for alias in definition.aliases if place_key(alias) != place_key(entity))
        if aliases:
            facts.append((f'{entity} 对应的登记名称包括：' + '、'.join(aliases) + '。') if chinese
                else f'{entity} is registered under the same identity as ' + ', '.join(aliases) + '.')
    for handle, observation in tools.observations.items():
        query = observation.get('query')
        if (observation.get('tool') != 'places.lookup' or observation.get('status') != 'succeeded'
                or tools.sources.get(handle, {}).get('tool') != 'places.lookup'
                or not isinstance(query, str) or not query.strip()
                or not any(query in clause and is_place_location_query(clause) for clause in clauses)):
            continue
        try:
            resolution = AddressResolution.model_validate(observation.get('resolution'))
            observed = datetime.fromisoformat(observation.get('observed_at', ''))
            fresh = observed.tzinfo is not None and 0 <= (datetime.now(UTC) - observed).total_seconds() <= 300
        except (ValidationError, TypeError):
            resolution = None
            fresh = False
        except ValueError:
            fresh = False
        if (resolution is not None and resolution.query_text == query
                and fresh and StationReferenceLookup._trusted(resolution)):
            facts.append(f'{query} 的本轮核实公共参考地址是：{resolution.standardized_address}。这不是已确认的具体入口或房源位置。'
                if chinese else f'The public reference verified for {query} is {resolution.standardized_address}. This is not a confirmed entrance or property location.')
        else:
            facts.append(f'本轮没有核实到 {query} 的具体位置，不能把查询尝试当作已定位。'
                if chinese else f'The location of {query} remains unverified in this turn; a lookup attempt is not a resolved location.')
        citations.append(handle)
    if not facts:
        return None
    return AgentStep(action='answer', reply='\n'.join(dict.fromkeys(facts[:3])),
        citations=tuple(dict.fromkeys(citations)))
