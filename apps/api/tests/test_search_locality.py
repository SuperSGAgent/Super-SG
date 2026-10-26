"""Retrieval must inspect local leads before paging, not fill with cheap remote beds."""

import pytest
from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine, inventory

from api.domain.search import ListingSearchRequest
from api.services.search import search_listings
from api.services.search_locality import (
    SearchLocality,
    default_locality,
    locality_match,
)

__all__ = ["engine", "inventory"]


def test_precise_coordinates_override_broad_region_label():
    context = SearchLocality(
        "Jurong East", ("jurong east",), latitude=1.33, longitude=103.74
    )
    assert locality_match(context, ("Jurong East",), (1.45, 103.82)) is None
    code, text = locality_match(context, ("unlabelled street",), (1.3301, 103.74))
    assert code == "DESTINATION_PRECISE_NEARBY" and "直线距离" in text
    assert (
        locality_match(context, ("Jurong East",), None)[0] == "DESTINATION_COARSE_HINT"
    )


def test_specific_address_is_not_a_district_default():
    assert (
        default_locality(
            ListingSearchRequest(
                destination_anchors=("2 International Business Park 609930",)
            )
        )
        is None
    )


def test_whole_inventory_locality_scan_before_limit_and_cursor(inventory):
    request = ListingSearchRequest(
        advisor_policy=True, destination_anchors=("大巴窑",), limit=2
    )
    diagnostics = {}
    with Session(inventory) as session:
        first = search_listings(session, request, locality_diagnostics=diagnostics)
        assert first.total == 60 and len(first.listings) == 2
        assert all("Toa Payoh" in row.address for row in first.listings)
        assert diagnostics["linked_local_candidates"] == 5
        assert diagnostics["without_precise_geo"] == 60
        seen = {row.listing_id for row in first.listings}
        cursor = first.next_cursor
        while cursor:
            page = search_listings(
                session, request.model_copy(update={"cursor": cursor})
            )
            seen.update(row.listing_id for row in page.listings)
            cursor = page.next_cursor
        assert len(seen) == 60
        other = search_listings(
            session, request.model_copy(update={"destination_anchors": ("牛车水",)})
        )
        assert other.total == 60 and len(other.listings) == 2
        # Explicit residential selection is not silently replaced by a work destination.
        explicit = search_listings(
            session, request.model_copy(update={"locations": ("Jurong East",)})
        )
        assert explicit.total == 55


def test_reference_change_invalidates_cursor(inventory):
    from api.services.search import SearchCursorError

    request = ListingSearchRequest(
        advisor_policy=True, destination_anchors=("大巴窑",), limit=2
    )
    with Session(inventory) as session:
        first = search_listings(session, request)
        with pytest.raises(SearchCursorError):
            search_listings(
                session,
                request.model_copy(update={"cursor": first.next_cursor}),
                locality=SearchLocality(
                    "大巴窑", ("Toa Payoh",), latitude=1.33, longitude=103.85
                ),
            )


def test_residential_district_uses_reference_but_multiple_destinations_not_silently_prioritized():
    assert default_locality(ListingSearchRequest(locations=('Jurong East',))).anchor == 'Jurong East'
    assert default_locality(ListingSearchRequest(destination_anchors=('Tampines', 'Bugis'))) is None


def test_soft_privacy_never_turns_conflicting_evidence_into_an_exclusion(inventory):
    from sqlalchemy import select

    from api.domain.screening import ScreeningCriterion
    from api.persistence.models import ListingObservation

    with Session(inventory) as session:
        original = session.scalars(select(ListingObservation)).first()
        fields = {column.key: getattr(original, column.key) for column in ListingObservation.__table__.columns
                  if column.key not in {'id', 'created_at'}}
        from datetime import UTC, datetime, timedelta
        fields['observed_at'] = datetime.now(UTC) + timedelta(seconds=1)
        observation = ListingObservation(**fields)
        observation.normalization_metadata = {'source_details': {'category': '床位出租'}, 'source_evidence': {'category':'单间租房'}}
        session.add(observation)
        session.flush()
        request = ListingSearchRequest(advisor_policy=True, criteria=(ScreeningCriterion(
            criterion_id='privacy', kind='SOFT', type='rental.privacy', target='private_room'),), limit=100)
        found = search_listings(session, request)
        assert found.total == 60
        assert any(row.observation_id == observation.id for row in found.listings)
        session.rollback()  # disposable fixture's unrelated rows remain unchanged


@pytest.mark.parametrize("hints", [
    {"destination_anchors": ("Jurong East",)},
    {"destination_anchors": ("Toa Payoh", "Jurong East")},
    {"soft_locations": ("Toa Payoh",)},
])
def test_only_explicit_residence_may_remove_otherwise_eligible_homes(inventory, hints):
    with Session(inventory) as session:
        baseline = search_listings(session, ListingSearchRequest(advisor_policy=True, limit=100))
        hinted = search_listings(session, ListingSearchRequest(advisor_policy=True, limit=100, **hints))
        assert {r.listing_id for r in hinted.listings} == {r.listing_id for r in baseline.listings}
        residence = search_listings(session, ListingSearchRequest(
            advisor_policy=True, limit=100, locations=("Toa Payoh",), **hints))
        assert residence.total == 5
        assert all("Toa Payoh" in r.address for r in residence.listings)


def test_literal_multiple_area_comparisons_split_but_never_split_a_street_address():
    from test_rental_constraint_fidelity import preference

    from api.domain.location_catalog import residential_alternatives
    from api.domain.preferences import PreferenceState
    from api.services.rental_search import search_request_for_preferences
    for literal in ['金文泰和女皇镇', '金文泰及女皇镇', 'Clementi and Queenstown']:
        parts = residential_alternatives(literal)
        assert len(parts) == 2
        req = search_request_for_preferences(PreferenceState(values=(preference('location.area', literal, 'soft'),)))
        assert not req.locations and req.soft_locations == parts
    assert residential_alternatives('10 Clementi Road and 20 College Road') == ('10 Clementi Road and 20 College Road',)
