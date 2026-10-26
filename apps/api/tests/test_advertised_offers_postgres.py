"""Source-derived party prices affect real search without rewriting observations."""
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.orm import Session
from test_rental_constraint_fidelity_postgres import engine

from api.domain.screening import ScreeningCriterion
from api.domain.search import ListingSearchRequest
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    Property,
    Unit,
)
from api.services.search import search_listings

__all__ = ["engine"]


def test_unlinked_normalized_price_survives_as_advertised_not_comparable_monthly_total(engine):
    from api.domain.preferences import PreferenceState
    from api.domain.rental_decision import decision_evidence
    with Session(engine) as session:
        source = ListingSource(id=uuid4(), source_type="manual", name="SPEC091 synthetic")
        session.add(source)
        session.flush()
        row = Listing(source_id=source.id, external_listing_id=str(uuid4()),
            unit=Unit(property=Property(name="Boon Keng", address="Boon Keng", property_type="hdb_block")),
            listing_type="room", status="active", publication_status="published", published_at=datetime.now(UTC),
            observations=[ListingObservation(observed_at=datetime.now(UTC), title="普通房", description="可两人，租金面议",
                asking_rent=Decimal(1650), currency="SGD", source_provenance="approved",
                normalization_rule_set_version="spec-002-v1", normalization_metadata={"fields": {
                    "monthly_rent_sgd": {"status": "PRESENT", "value": "1650", "rule_id": "source_field"}}})])
        session.add(row)
        session.flush()
        result = search_listings(session, ListingSearchRequest(advisor_policy=True, rental_mode="shared", limit=100))
        found = next(r for r in result.listings if r.listing_id == row.id)
        assert found.monthly_rent_sgd is None
        decision = decision_evidence(found, PreferenceState())
        assert decision.advertised_fields[0].amount == 1650
        assert decision.advertised_fields[0].reference.endswith(":monthly_rent_sgd")
        assert decision.comparable_monthly_total is None
        session.refresh(row.observations[0])
        assert row.observations[0].asking_rent == 1650
        session.rollback()


def test_missing_canonical_couple_offer_is_searchable_at_correct_total_price(engine):
    with Session(engine) as session:
        source = ListingSource(id=uuid4(), source_type="manual", name="SPEC077 synthetic")
        session.add(source)
        session.flush()
        rows = []
        for text in ("主人房，两个人住1200一个月", "普通房招一位男生，每月900"):
            row = Listing(source_id=source.id, external_listing_id=str(uuid4()),
                unit=Unit(property=Property(name="Bedok", address="37 Bedok", property_type="hdb_block")),
                listing_type="room", status="active", publication_status="published",
                published_at=datetime.now(UTC), observations=[ListingObservation(
                    observed_at=datetime.now(UTC), title="SPEC077 room", description=text,
                    currency="SGD", asking_rent=None, source_provenance="approved",
                    normalization_rule_set_version="spec-002-v1", normalization_metadata={"fields": {}})])
            session.add(row)
            rows.append(row)
        session.flush()
        request = ListingSearchRequest(advisor_policy=True, rental_mode="shared", limit=100,
            criteria=(ScreeningCriterion(criterion_id="people", kind="HARD", type="minimum_supported_occupants", target=2),
                      ScreeningCriterion(criterion_id="price", kind="HARD", type="maximum_monthly_rent_sgd", target=1250)))
        result = search_listings(session, request)
        by_id = {row.listing_id: row for row in result.listings}
        assert rows[1].id not in by_id
        room = by_id[rows[0].id]
        assert room.monthly_rent_sgd == room.two_occupant_rent_sgd == Decimal(1200)
        assert room.two_occupants_allowed is True
        price = next(d for d in room.screening.decisions if d.criterion_id == "price")
        assert price.status == "HARD_PASS"
        assert "两个人住1200一个月" in price.evidence.normalization_provenance_reference
        cheaper = request.model_copy(update={"criteria": (request.criteria[0], request.criteria[1].model_copy(update={"target": 1150}))})
        assert rows[0].id not in {r.listing_id for r in search_listings(session, cheaper).listings}
        session.refresh(rows[0].observations[0])
        assert rows[0].observations[0].asking_rent is None
        assert rows[0].observations[0].two_occupant_rent_sgd is None
        session.rollback()
