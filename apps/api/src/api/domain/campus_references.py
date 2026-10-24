"""Reversible default endpoint, not a confirmed user or property fact."""
from api.domain.location_catalog import place_key

NUS_ALIASES = frozenset(place_key(s) for s in (
    "NUS", "National University of Singapore", "新加坡国立大学",
    "NUS Kent Ridge", "NUS Kent Ridge campus", "NUS Kent Ridge主校区",
    "NUS Kent Ridge校区", "新加坡国立大学肯特岗校区",
))
NUS_QUERY = "NATIONAL UNIVERSITY OF SINGAPORE (UNIVERSITY HALL)"
NUS_DISCLOSURE = "未指定具体院系时，以NUS Kent Ridge主校区University Hall（21 Lower Kent Ridge Road）为可修改参考点；不是实际院系入口。"

SMU_ALIASES = frozenset(place_key(s) for s in (
    "SMU", "Singapore Management University", "新加坡管理大学", "新加坡管理大學",
    "SMU campus", "SMU校区",
))
SMU_QUERY = "SINGAPORE MANAGEMENT UNIVERSITY (ADMIN BLDG)"
SMU_DISCLOSURE = "未指定教学楼时，先按SMU行政楼（81 Victoria Street）计算；具体教学楼可随时更换。"


def default_campus(query):
    return place_key(query) in NUS_ALIASES | SMU_ALIASES


# Exact named-faculty aliases are resolution identities, NOT a default campus.
# Official building: https://www.smu.edu.sg/campus-life/visiting-smu/wayfinding/school-of-accountancy
# Administrative offices may relocate; this identifies the teaching building only.
SMU_ACCOUNTANCY_QUERY = "SINGAPORE MANAGEMENT UNIVERSITY (SCHOOL OF ACCOUNTANCY)"
EXPLICIT_CAMPUS_QUERIES = {
    place_key(alias): SMU_ACCOUNTANCY_QUERY
    for alias in ("SMU会计学院", "SMU會計學院", "新加坡管理大学会计学院",
                  "SMU School of Accountancy", "Singapore Management University School of Accountancy")
}


def campus_query(query):
    key = place_key(query)
    if key in SMU_ALIASES:
        return SMU_QUERY
    if key in NUS_ALIASES:
        return NUS_QUERY
    return EXPLICIT_CAMPUS_QUERIES.get(key)


def campus_disclosure(query):
    return SMU_DISCLOSURE if place_key(query) in SMU_ALIASES else NUS_DISCLOSURE
