"""Source-backed defaults and public origin evidence are not property facts."""

from types import SimpleNamespace

from api.domain.campus_references import campus_query, campus_search_terms
from api.domain.location_catalog import station_reference
from api.domain.reference_points import origin_reference_points
from api.domain.search import ListingSearchRequest
from api.enrichment.domain import AddressResolution
from api.services.reference_commutes import resolve_origin_reference
from api.services.search_locality import default_locality


def test_institution_defaults_are_separate_from_explicit_campuses_and_area_hints():
    assert campus_query("NTU") == "NANYANG TECHNOLOGICAL UNIVERSITY (ADMINISTRATION BUILDING)"
    assert campus_query("南洋理工大学") == campus_query("NTU 主校区")
    assert campus_query("NTU Novena campus") is None
    assert "jurong west" in campus_search_terms("NTU")
    assert "bras basah" not in campus_search_terms("NTU")
    assert campus_query("SIM") == "461 CLEMENTI ROAD SIM HEADQUARTERS SINGAPORE 599491"
    assert campus_query("SIM Academy") == "41 NAMLY AVENUE SIM MANAGEMENT HOUSE SINGAPORE 267616"
    assert campus_query("SIM unknown department") is None
    assert "clementi" in campus_search_terms("SIM")
    assert "bras basah" in campus_search_terms("SMU")
    assert "kent ridge" not in campus_search_terms("SMU")
    assert campus_query("SMU会计学院") != campus_query("SMU")


def test_bilingual_station_names_and_codes_not_limited_to_old_area_whitelist():
    for raw in ("阿裕尼地铁站", "Aljunied MRT", "EW9"):
        assert station_reference(raw).query == "ALJUNIED MRT STATION"
    assert station_reference("海军部MRT").query == "ADMIRALTY MRT STATION"
    assert station_reference("JurongEastMRT").query == "JURONG EAST MRT STATION"
    assert campus_query("SMU行政楼") == campus_query("SMU")
    assert station_reference("Kaki Bukit MRT").query == "KAKI BUKIT MRT STATION"
    assert station_reference("123 Aljunied Road 123456") is None
    # An explicit station absent from the old dataset is only a provider query,
    # never an operational/coordinate claim.
    assert station_reference("Future Park MRT").query == "FUTURE PARK MRT STATION"


def test_exact_title_and_description_spans_are_retained_without_nearest_claim():
    points = origin_reference_points(None, {}, title="阿裕尼地铁站附近普通房",
                                    description="also near Kranji MRT station")
    assert [(p.query, p.source_field) for p in points] == [
        ("阿裕尼地铁站", "title"), ("Kranji MRT station", "description")]
    assert not origin_reference_points(None, {}, title="not near Aljunied MRT")


def test_unresolved_address_falls_back_to_source_station_without_property_write():
    points = origin_reference_points(None, {"source_details": {
        "address": "999 Wrong Road", "mrt": "Aljunied MRT"}})
    calls = []

    def resolve(query):
        calls.append(query)
        if query == "999 Wrong Road":
            return AddressResolution(query_text=query, precision="unresolved", ambiguous=False)
        return AddressResolution(query_text=query, standardized_address="81 Lorong 25 Geylang",
                                 latitude=1.316, longitude=103.882, precision="building",
                                 ambiguous=False, provider_version="common-elastic-v2")

    point, result, attempts = resolve_origin_reference(points, SimpleNamespace(resolve=resolve))
    assert result.latitude == 1.316
    assert point.source_field == "source_details.mrt"
    assert len(calls) == len(attempts) == 2


def test_sim_locality_is_retrieval_hint_not_a_residence_filter():
    request = ListingSearchRequest(destination_anchors=("SIM",))
    locality = default_locality(request)
    assert locality.anchor == "SIM" and "clementi" in locality.terms
    assert not request.locations


def test_source_named_main_campus_forms_share_identity_without_overriding_other_sites():
    for name in ("SIM金文泰主校区", "SIM金文泰校区", "SIM Clementi main campus",
                 "Singapore Institute of Management Clementi campus", "新加坡管理学院金文泰校区"):
        assert campus_query(name) == campus_query("SIM")
    assert campus_query("SIM Academy") != campus_query("SIM")
    assert campus_query("SIM unknown department") is None
