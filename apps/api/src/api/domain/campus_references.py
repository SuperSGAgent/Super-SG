"""Reversible default endpoint, not a confirmed user or property fact."""
from api.domain.location_catalog import place_key

NUS_ALIASES = frozenset(place_key(s) for s in (
    "NUS", "National University of Singapore", "新加坡国立大学",
    "NUS Kent Ridge", "NUS Kent Ridge campus", "NUS Kent Ridge主校区",
    "NUS Kent Ridge校区", "新加坡国立大学肯特岗校区",
))
NUS_QUERY = "NATIONAL UNIVERSITY OF SINGAPORE (UNIVERSITY HALL)"
NUS_DISCLOSURE = "未指定具体院系时，以NUS Kent Ridge主校区University Hall（21 Lower Kent Ridge Road）为可修改参考点；不是实际院系入口。"

def default_campus(query):
    return place_key(query) in NUS_ALIASES
