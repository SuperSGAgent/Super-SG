"""Reversible default endpoint, not a confirmed user or property fact."""
from api.domain.location_catalog import place_key

NUS_ALIASES = frozenset(place_key(s) for s in (
    "NUS", "National University of Singapore", "新加坡国立大学", "国大", "國大",
    "NUS主校区", "NUS 主校区", "NUS main campus", "NUS Kent Ridge", "NUS Kent Ridge campus", "NUS Kent Ridge主校区",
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

# Exact named-faculty aliases are resolution identities, NOT a default campus.
# Official building: https://www.smu.edu.sg/campus-life/visiting-smu/wayfinding/school-of-accountancy
# Administrative offices may relocate; this identifies the teaching building only.
SMU_ACCOUNTANCY_QUERY = "SINGAPORE MANAGEMENT UNIVERSITY (SCHOOL OF ACCOUNTANCY)"
EXPLICIT_CAMPUS_QUERIES = {
    place_key(alias): SMU_ACCOUNTANCY_QUERY
    for alias in ("SMU会计学院", "SMU會計學院", "新加坡管理大学会计学院",
                  "SMU School of Accountancy", "Singapore Management University School of Accountancy")
}



# Source-linked institution defaults are data, not intent-routing branches.
# Explicitly named campuses/buildings always resolve before broad defaults.
CAMPUS_REFERENCES = (
    # Official contact address; exact named building was also resolved uniquely
    # by OneMap. The broad street/postal query has multiple campus buildings.
    {"aliases": frozenset(place_key(s) for s in ("NTU", "Nanyang Technological University", "南洋理工大学", "南洋理工大學", "NTU主校区", "NTU 主校区", "NTU main campus")),
     "query": "NANYANG TECHNOLOGICAL UNIVERSITY (ADMINISTRATION BUILDING)",
     "disclosure": "未指定院系时，先按NTU云南园主校区行政楼（50 Nanyang Avenue）计算；不是实际教学楼入口，可随时更换。",
     "terms": ("jurong west", "裕廊西", "pioneer", "先驱", "boon lay", "文礼", "nanyang", "南洋"),
     "source": "https://www.ntu.edu.sg/about-us/contact-us"},
    {"aliases": NUS_ALIASES, "query": NUS_QUERY, "disclosure": NUS_DISCLOSURE,
     "terms": ("clementi", "金文泰", "buona vista", "west coast", "queenstown", "女皇镇", "commonwealth", "dover", "pasir panjang", "one-north", "kent ridge"),
     "source": "https://nus.edu.sg/"},
    {"aliases": SMU_ALIASES, "query": SMU_QUERY, "disclosure": SMU_DISCLOSURE,
     "terms": ("bras basah", "bencoolen", "dhoby ghaut", "bugis", "武吉士", "city hall"),
     "source": "https://www.smu.edu.sg/campus-life/visiting-smu"},
    {"aliases": frozenset(place_key(s) for s in ("SIM", "Singapore Institute of Management", "SIM Singapore Institute of Management", "新加坡管理学院", "SIM main campus", "SIM主校区", "SIM金文泰主校区", "SIM金文泰校区", "SIM Clementi campus", "SIM Clementi main campus", "Singapore Institute of Management Clementi campus", "新加坡管理学院金文泰校区")),
     "query": "461 CLEMENTI ROAD SIM HEADQUARTERS SINGAPORE 599491",
     "disclosure": "未指定校区时，先按SIM金文泰主校区（461 Clementi Road）计算；具体校区可更换。",
     "terms": ("clementi", "金文泰", "dover", "杜佛", "king albert park", "bukit timah", "bukit batok", "武吉巴督"),
     "source": "https://www.sim.edu.sg/contact-us"},
)
EXPLICIT_CAMPUS_QUERIES.update({place_key(alias): SMU_QUERY
                               for alias in ("SMU行政楼", "SMU行政大楼", "SMU admin building", "SMU administration building")})
EXPLICIT_CAMPUS_QUERIES.update({place_key(alias): "41 NAMLY AVENUE SIM MANAGEMENT HOUSE SINGAPORE 267616"
                               for alias in ("SIM Academy", "SIM Namly", "SIM Namly Avenue", "SIM南利校区")})


def campus_reference(query):
    key = place_key(query)
    return next((r for r in CAMPUS_REFERENCES if key in r["aliases"]), None)


def default_campus(query):
    return campus_reference(query) is not None


def campus_query(query):
    key = place_key(query)
    if key in EXPLICIT_CAMPUS_QUERIES:
        return EXPLICIT_CAMPUS_QUERIES[key]
    reference = campus_reference(query)
    return reference["query"] if reference else None


def campus_disclosure(query):
    reference = campus_reference(query)
    return reference["disclosure"] if reference else "采用明确指定的校区或建筑，不替换成主校区。"


def campus_search_terms(query):
    reference = campus_reference(query)
    return reference["terms"] if reference else ()
