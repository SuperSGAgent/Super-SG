"""Frozen name/proof regressions; synthetic provider, no HTTP/model/database."""
from types import SimpleNamespace

import pytest

from api.domain.campus_references import CAMPUS_REFERENCES, NUS_QUERY
from api.enrichment.domain import AddressCandidate, AddressResolution
from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    AddressProviderError,
)
from api.services.dynamic_places import (
    DynamicPlaceLookup,
    child_name_matches,
    child_search_name,
    compatible_expansion,
    contextual_child,
)

NTU_QUERY = CAMPUS_REFERENCES[0]["query"]
RAW = "NTU南洋商学院"
FULL_PROPOSAL = "Nanyang Technological University Nanyang Business School"
SCHOOL = "NANYANG TECHNOLOGICAL UNIVERSITY (S3) (NANYANG BUSINESS SCHOOL)"


def point(building, *, latitude=1.300, longitude=103.70, address=None):
    candidate = AddressCandidate(
        building=building, address=address or "1 SYNTHETIC ROAD " + building,
        latitude=latitude, longitude=longitude,
    )
    return AddressResolution(
        query_text=building, standardized_address=candidate.address,
        latitude=latitude, longitude=longitude, precision="building", ambiguous=False,
        candidates=[candidate], provider_version="common-elastic-v2",
    )


def missing(query):
    return AddressResolution(query_text=query, precision="unresolved", ambiguous=False)


def search(query, *points):
    return AddressResolution(query_text=query, precision="area", ambiguous=True,
                             candidates=[p.candidates[0] for p in points])


@pytest.mark.parametrize("raw,proposal,expected", [
    (RAW, FULL_PROPOSAL, True),
    (RAW, "Nanyang Business School NTU", True),
    ("南洋理工大学南洋商学院", FULL_PROPOSAL, True),
    ("NUS计算机学院", "National University of Singapore School of Computing", True),
    ("国大计算机学院", "NUS School of Computing", True),
    ("國大計算機學院", "School of Computing NUS", True),
    (RAW, "NUS Nanyang Business School", False),
    (RAW, "NTU School of Computing", False),
    ("NTU医学院", FULL_PROPOSAL, False),
    ("NUS计算机学院", "NUS School of Accountancy", False),
    ("NUS商学院", "NUS Business School of Medicine", False),
    ("NTU工学院", "NTU Engineering Business School", False),
    ("NUS 21 Lower Kent Ridge Road 119077", "NUS School of Computing", False),
])
def test_parent_bound_facility_semantics_admit_queries_not_coordinates(raw, proposal, expected):
    assert compatible_expansion(raw, proposal) is expected


@pytest.mark.parametrize("raw,expected", [
    ("南洋商学院", "business school"), ("商學院", "business school"),
    ("计算机学院", "school of computing"), ("計算機學院", "school of computing"),
    ("Nanyang Business School", "Nanyang Business School"),
])
def test_category_suffix_translation_is_not_a_named_place_registry(raw, expected):
    assert child_search_name(raw) == expected


def test_parent_suffix_does_not_strip_an_address():
    assert contextual_child("Nanyang Business School NTU") == ("Nanyang Business School", NTU_QUERY)
    assert contextual_child("50 Nanyang Avenue NTU") is None


@pytest.mark.parametrize("building,child,expected", [
    (SCHOOL, "Nanyang Business School", True),
    ("UNIVERSITY (SCHOOL OF COMPUTING (COM1))", "School of Computing", True),
    ("UNIVERSITY（SCHOOL OF COMPUTING）（COM1）", "School of Computing", True),
    ("UNIVERSITY (NOT NANYANG BUSINESS SCHOOL)", "Nanyang Business School", False),
    ("UNIVERSITY (NANYANG BUSINESS SCHOOL ALUMNI CLUB)", "Nanyang Business School", False),
    ("UNIVERSITY (SCHOOL OF ACCOUNTANCY)", "School of Computing", False),
])
def test_embedded_child_requires_whole_source_component(building, child, expected):
    assert child_name_matches(building, child) is expected


@pytest.mark.parametrize("proposal", [FULL_PROPOSAL, "Nanyang Business School NTU"])
def test_retained_english_proposals_resolve_wrapped_school_with_four_verified_attempts(proposal):
    school = point(SCHOOL)
    parent = point("NANYANG TECHNOLOGICAL UNIVERSITY (ADMINISTRATION BUILDING)", latitude=1.301)
    responses = {"Nanyang Business School": search("Nanyang Business School", school),
                 NTU_QUERY: parent, school.standardized_address: school}
    calls = []
    def resolve(query):
        calls.append(query)
        return responses.get(query, missing(query))
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), (proposal,))
    result = lookup.resolve(RAW)
    assert result.standardized_address == school.standardized_address
    assert result.query_text == RAW
    assert lookup.rejected_alternatives == []
    assert calls == lookup.attempts == [RAW, "Nanyang Business School", NTU_QUERY, school.standardized_address]


def test_already_precise_child_keeps_existing_three_attempt_parent_fenced_contract():
    school = point("SCHOOL OF COMPUTING")
    calls = []
    def resolve(query):
        calls.append(query)
        if query in {"school of computing", school.standardized_address}:
            return school
        if query == NUS_QUERY:
            return point("PARENT")
        return missing(query)
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve))
    result = lookup.resolve("NUS计算机学院")
    assert result.standardized_address == school.standardized_address
    assert calls == lookup.attempts == ["NUS计算机学院", "school of computing", NUS_QUERY]


def computing_lookup(points, *, parent=None, exact=None, reverse=False):
    query = "School of Computing"
    candidates = tuple(reversed(points)) if reverse else points
    responses = {query: search(query, *candidates), NUS_QUERY: parent or point("PARENT", latitude=1.301)}
    responses.update({p.standardized_address: (exact or p) for p in points})
    calls = []
    def resolve(raw):
        calls.append(raw)
        return responses.get(raw, missing(raw))
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), ("National University of Singapore School of Computing",))
    return lookup, calls


@pytest.mark.parametrize("reverse", [False, True])
def test_cohesive_same_department_complex_elects_stable_reverified_public_building(reverse):
    first = point("NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF COMPUTING (COM1))")
    second = point("NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF COMPUTING (COM2))", latitude=1.302)
    lookup, calls = computing_lookup((first, second), reverse=reverse)
    result = lookup.resolve("NUS计算机学院")
    assert result.standardized_address == first.standardized_address
    assert result.query_text == "NUS计算机学院"
    assert calls == lookup.attempts == ["NUS计算机学院", "School of Computing", NUS_QUERY, first.standardized_address]


@pytest.mark.parametrize("case", ["wrong-faculty", "far", "multi-cluster", "foreign-institution", "precise-far", "precise-name-changed"])
def test_facility_proof_never_rescues_wrong_far_or_conflicting_source(case):
    school = point("NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF COMPUTING)")
    points = (school,)
    exact = None
    if case == "wrong-faculty":
        points = (point("NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF ACCOUNTANCY)"),)
    elif case == "far":
        points = (point(school.candidates[0].building, latitude=1.4),)
    elif case == "multi-cluster":
        points = (school, point(school.candidates[0].building, latitude=1.308))
    elif case == "foreign-institution":
        points = (point("NANYANG TECHNOLOGICAL UNIVERSITY (SCHOOL OF COMPUTING)"),)
    elif case == "precise-far":
        exact = point(school.candidates[0].building, latitude=1.4, address=school.standardized_address)
    else:
        exact = point("NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF ACCOUNTANCY)", address=school.standardized_address)
    lookup, calls = computing_lookup(points, exact=exact)
    result = lookup.resolve("NUS计算机学院")
    assert result.latitude is None and result.longitude is None
    assert calls == lookup.attempts
    assert len(calls) <= 4


def test_two_different_named_business_schools_are_not_one_generic_category_complex():
    first = point("SYNTHETIC UNIVERSITY (FIRST BUSINESS SCHOOL)")
    second = point("SYNTHETIC UNIVERSITY (SECOND BUSINESS SCHOOL)", latitude=1.301)
    calls = []
    def resolve(query):
        calls.append(query)
        if query == "business school":
            return search(query, first, second)
        if query == NTU_QUERY:
            return point("PARENT")
        if query in {first.standardized_address, second.standardized_address}:
            raise AssertionError("Different school identities cannot elect an arbitrary precise address")
        return missing(query)
    result = DynamicPlaceLookup(SimpleNamespace(resolve=resolve)).resolve("NTU商学院")
    assert result.latitude is None
    assert calls == ["NTU商学院", "business school", NTU_QUERY]


@pytest.mark.parametrize("failure_at", [RAW, "Nanyang Business School", NTU_QUERY, "exact-address"])
def test_authentication_failures_stop_all_facility_fanout(failure_at):
    school = point(SCHOOL)
    target = school.standardized_address if failure_at == "exact-address" else failure_at
    calls = []
    def resolve(query):
        calls.append(query)
        if query == target:
            raise AddressProviderAuthenticationError
        if query == NTU_QUERY:
            return point("PARENT")
        return search(query, school) if query == "Nanyang Business School" else missing(query)
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), (FULL_PROPOSAL,))
    with pytest.raises(AddressProviderAuthenticationError):
        lookup.resolve(RAW)
    assert calls == lookup.attempts
    assert calls[-1] == target
    assert len(calls) <= 4


def test_second_admitted_name_cannot_extend_the_original_four_attempt_budget():
    calls = []
    foreign = point("NATIONAL UNIVERSITY OF SINGAPORE (NANYANG BUSINESS SCHOOL)")
    def resolve(query):
        calls.append(query)
        if query == "Nanyang Business School":
            return search(query, foreign)
        if query == NTU_QUERY:
            return point("PARENT")
        return missing(query)
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), (FULL_PROPOSAL, "NTU Business School"))
    assert lookup.resolve(RAW).latitude is None
    assert calls == lookup.attempts == [RAW, "Nanyang Business School", NTU_QUERY, "Business School"]


def test_complex_diameter_is_pairwise_not_only_distance_from_first_building():
    points = tuple(point(f"NATIONAL UNIVERSITY OF SINGAPORE (SCHOOL OF COMPUTING (COM{i}))", latitude=lat)
                   for i, lat in enumerate((1.300, 1.296, 1.304), 1))
    lookup, calls = computing_lookup(points)
    assert lookup.resolve("NUS计算机学院").latitude is None
    assert calls == ["NUS计算机学院", "School of Computing", NUS_QUERY]


def test_retryable_literal_failure_keeps_original_budget_and_recovery_proofs():
    school = point(SCHOOL)
    calls = []
    def resolve(query):
        calls.append(query)
        if query == RAW:
            raise AddressProviderError("ReadTimeout")
        if query == "Nanyang Business School":
            return search(query, school)
        if query == NTU_QUERY:
            return point("PARENT")
        if query == school.standardized_address:
            return school
        raise AssertionError("Unexpected provider query")
    lookup = DynamicPlaceLookup(SimpleNamespace(resolve=resolve), (FULL_PROPOSAL,))
    assert lookup.resolve(RAW).standardized_address == school.standardized_address
    assert len(calls) == len(lookup.attempts) == 4
