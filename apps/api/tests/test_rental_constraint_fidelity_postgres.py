"""SPEC-036 against disposable PostgreSQL, never an application database."""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as migrated_engine
from test_rental_constraint_fidelity import preference, request_for

from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)
from api.services.recommendations import RecommendationService
from api.services.search import SearchCursorError, search_listings


def validate_test_database(url, environ):
    local = url.port == 55322 and (url.database or "").startswith(
        "acceptance_spec036_tests_"
    )
    ci = (
        environ.get("CI") == "true"
        and environ.get("GITHUB_ACTIONS") == "true"
        and url.port == 5432
        and url.database == "postgres"
    )
    if url.host != "127.0.0.1" or not (local or ci):
        raise ValueError("An explicitly disposable SPEC-036 database is required")


@pytest.fixture(scope="module")
def engine():
    validate_test_database(make_url(os.environ["TEST_DATABASE_URL"]), os.environ)
    yield from migrated_engine.__wrapped__()


@pytest.fixture(scope="module")
def inventory(engine):
    now = datetime.now(UTC)
    source = uuid4()
    with Session(engine) as session, session.begin():
        session.add(
            ListingSource(id=source, source_type="manual", name="SPEC036 synthetic")
        )
        for index in range(60):
            # The preferred location is intentionally beyond the old 50-row cutoff.
            address = f"{index} " + ("Toa Payoh" if index >= 55 else "Jurong East")
            status = ["furnished", "partially_furnished", "unfurnished", None][
                index % 4
            ]
            session.add(
                Listing(
                    source_id=source,
                    external_listing_id=f"spec036-{index}",
                    unit=Unit(
                        property=Property(
                            name=address, address=address, property_type="hdb_block"
                        )
                    ),
                    listing_type="whole_unit",
                    status="active",
                    publication_status="published",
                    published_at=now - timedelta(seconds=index),
                    observations=[
                        ListingObservation(
                            observed_at=now,
                            title=f"SPEC036-{index}",
                            description="明确月租计价的合成测试数据。",
                            asking_rent=Decimal(3500 if index == 59 else 2500),
                            currency="SGD",
                            bedrooms=1 if index == 58 else 2,
                            furnishing=status,
                            max_occupants=3,
                            normalization_rule_set_version="spec-002-v1",
                            source_provenance="approved",
                            normalization_metadata={"fields": {}},
                        )
                    ],
                )
            )
    return engine


def search(engine, request):
    with Session(engine) as session:
        return search_listings(session, request)


def test_soft_recall_and_alias_bonus_before_pagination(inventory):
    base = search(inventory, ListingSearchRequest(limit=100))
    soft = ListingSearchRequest(soft_locations=("大巴窑",), limit=50)
    first = search(inventory, soft)
    assert first.total == base.total == 60
    assert "Toa Payoh" in first.listings[0].address
    assert any("Jurong East" in item.address for item in first.listings)
    assert first.next_cursor
    second = search(inventory, soft.model_copy(update={"cursor": first.next_cursor}))
    assert len({item.listing_id for item in first.listings + second.listings}) == 60
    repeated = search(inventory, soft)
    assert [item.listing_id for item in repeated.listings] == [
        item.listing_id for item in first.listings
    ]
    all_soft = search(inventory, soft.model_copy(update={"limit": 100}))
    aliases = search(
        inventory,
        ListingSearchRequest(
            soft_locations=("Toa Payoh", "大巴窑", "Toa Payoh"), limit=100
        ),
    )
    assert [(x.listing_id, x.deterministic_score) for x in aliases.listings] == [
        (x.listing_id, x.deterministic_score) for x in all_soft.listings
    ]
    base_scores = {x.listing_id: x.deterministic_score for x in base.listings}
    for item in all_soft.listings:
        matched = "Toa Payoh" in item.address
        assert item.deterministic_score == (
            base_scores[item.listing_id] * Decimal("0.95") + (5 if matched else 0)
        ).quantize(Decimal("0.01"))
        assert (
            any(reason.code == "SOFT_LOCATION_MATCHED" for reason in item.match_reasons)
            == matched
        )
        assert 0 <= item.deterministic_score <= 100
    with pytest.raises(SearchCursorError):
        search(
            inventory,
            ListingSearchRequest(
                soft_locations=("Jurong East",), cursor=first.next_cursor
            ),
        )


def test_hard_and_ambiguous_locations(inventory):
    hard = search(inventory, ListingSearchRequest(locations=("大巴窑",), limit=100))
    assert hard.total == 5
    soft = search(inventory, ListingSearchRequest(soft_locations=("中部",), limit=100))
    base = search(inventory, ListingSearchRequest(limit=100))
    assert soft.total == 60
    assert soft.soft_location_resolutions[0].status == "ambiguous"
    assert [(x.listing_id, x.deterministic_score) for x in soft.listings] == [
        (x.listing_id, x.deterministic_score) for x in base.listings
    ]
    assert "软偏好" in RecommendationService._disclosures(soft, ())[0]
    assert (
        search(
            inventory, ListingSearchRequest(locations=("central",))
        ).location_resolution.status
        == "ambiguous"
    )


def test_hard_transit_known_failures_counts_and_exclusion(inventory):
    request = request_for(
        preference("transit.mrt", "必须靠近 MRT"),
        preference("commute.max_minutes", 30),
        preference("budget.max_monthly_sgd", 3000),
        preference("bedrooms.minimum", 2),
    )
    result = search(inventory, request.model_copy(update={"limit": 100}))
    assert result.total == result.needs_confirmation_total == 58
    assert result.eligible_total == 0
    assert result.rejected_total == 2
    assert all(item.eligibility == "needs_confirmation" for item in result.listings)
    assert all(
        {"transit.mrt", "commute.max_minutes"} <= set(item.missing_fields)
        for item in result.listings
    )
    assert all(
        RecommendationService._candidate(item, None).category == "needs_confirmation"
        for item in result.listings
    )
    assert (
        search(inventory, request.model_copy(update={"include_unknown": False})).total
        == 0
    )
    softened = request_for(preference("transit.mrt", "near MRT", "soft"))
    assert search(inventory, softened).eligible_total == 60


def test_furnishing_hard_soft_and_missing_evidence(inventory):
    hard = search(
        inventory,
        request_for(preference("furnishing", "家具齐全")).model_copy(
            update={"limit": 100}
        ),
    )
    assert hard.eligible_total == 15
    assert hard.needs_confirmation_total == 15
    assert hard.rejected_total == 30
    assert [x.eligibility for x in hard.listings[:15]] == ["eligible"] * 15
    assert all(x.furnished_status in ("furnished", None) for x in hard.listings)
    soft = search(
        inventory,
        request_for(preference("furnishing", "家具齐全", "soft")).model_copy(
            update={"limit": 100}
        ),
    )
    assert soft.total == soft.eligible_total == 60
    misses = [
        RecommendationService._candidate(x, None)
        for x in soft.listings
        if x.furnished_status == "partially_furnished"
    ]
    assert all(x.tradeoffs for x in misses)
    unknown = search(inventory, request_for(preference("furnishing", "不要没有家具")))
    assert unknown.needs_confirmation_total == 60 and unknown.eligible_total == 0
    # This test never changes facts to make requirements pass.
    with Session(inventory) as session:
        assert len(session.scalars(select(ListingObservation)).all()) == 60
