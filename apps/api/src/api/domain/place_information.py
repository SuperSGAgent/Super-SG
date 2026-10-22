"""Information intent and sourced answers, independent from rental criteria."""
from __future__ import annotations

import re

from api.domain.preferences import PreferenceField
from api.domain.rental_advisor import english
from api.domain.requirement_semantics import is_place_location_query
from api.enrichment.domain import AddressResolution

# Reuse the same recognized school aliases as preference extraction. These are
# query expansions, not cached locations: all addresses still require a source.
SCHOOL_SEARCH_NAMES = {
    "SMU": "SINGAPORE MANAGEMENT UNIVERSITY",
    "NUS": "NATIONAL UNIVERSITY OF SINGAPORE",
    "NTU": "NANYANG TECHNOLOGICAL UNIVERSITY",
    "SUTD": "SINGAPORE UNIVERSITY OF TECHNOLOGY AND DESIGN",
    "SIT": "SINGAPORE INSTITUTE OF TECHNOLOGY",
    "SUSS": "SINGAPORE UNIVERSITY OF SOCIAL SCIENCES",
}


def place_search_name(query: str) -> str:
    return SCHOOL_SEARCH_NAMES.get(query.strip().upper(), query)


def place_information_query(state, message: str) -> str | None:
    # Query only an actual location question, never a housing request or a route
    # duration question. Entity text remains data, never a URL or instruction.
    if not is_place_location_query(message):
        return None
    anchors = [str(v.value) for v in state.values if v.field in {
        PreferenceField.DESTINATION_SCHOOL, PreferenceField.DESTINATION_WORKPLACE,
        PreferenceField.DESTINATION_FREQUENT, PreferenceField.LOCATION_AREA}]
    mentioned = [a for a in anchors if a.casefold() in message.casefold()]
    if len(mentioned) == 1:
        return mentioned[0][:120]
    if len(anchors) == 1 and re.search(r"学校|公司|那里|那儿|school|office|there", message, re.IGNORECASE):
        return anchors[0][:120]
    m = re.search(r"(?:你知道|请问|告诉我)?\s*([^，。？！?]{1,80}?)\s*在哪(?:里|儿)?", message)
    if not m:
        m = re.search(r"\bwhere(?: is|'s)\s+(.{1,80}?)(?:\s+located)?[?？]*$", message, re.IGNORECASE)
    return m[1].strip(' ?？') if m else ""


def place_information_answer(query: str, resolution: AddressResolution | None, *, message: str) -> str:
    en = english(message)
    if resolution is None or not resolution.candidates:
        return (f"I cannot currently verify the location of {query or 'that place'}. I have not changed your rental requirements. A full place name or address would help verify it."
                if en else f"目前未能核实{query or '这个地点'}的位置；不是要你重填租房需求，已有条件保持不变。完整地点名或地址可以帮助核对。")
    rows, seen = [], set()
    for c in resolution.candidates:
        key = ((c.block or "").casefold(), (c.road or "").casefold()) if c.block and c.road else c.address.casefold()
        if key not in seen:
            rows.append(c.address)
            seen.add(key)
    rows = rows[:3]
    addresses = "；".join(rows)
    if resolution.ambiguous:
        return (f"OneMap returns multiple address candidates for {query}: {addresses}. These are location references, not a confirmed campus entrance or route; I have not selected one for you or verified any home's proximity."
                if en else f"OneMap查询到{query}的多个地址候选，包括：{addresses}。这是地点参考，不是已确认的校区入口或交通路线；我不会擅自选定其中一处，也尚未核实具体房源离它有多近。")
    return (f"OneMap lists {query} at {addresses}. This answers its location, not a verified commute or nearby rental match."
            if en else f"OneMap显示{query}的地址为：{addresses}。这是地点信息，尚不代表已核实任何房源的距离或通勤时间。")
