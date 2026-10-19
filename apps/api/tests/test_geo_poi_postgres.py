from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_owner_listing_postgres import engine as migrated_engine

from api.domain.search import GeoCircle, ListingSearchRequest
from api.enrichment.domain import (
    AddressResolution,
    ManualGeoCorrection,
    PlaceRecordInput,
    PlaceSnapshotInput,
)
from api.enrichment.official_places import OfficialPlaceError
from api.persistence.models import (
    Listing,
    ListingObservation,
    ListingSource,
    PlaceSnapshotFeature,
    Property,
    Unit,
)
from api.services.enrichment import EnrichmentConflictError, EnrichmentService
from api.services.search import search_listings


@pytest.fixture(scope="module")
def engine():
    for db in migrated_engine.__wrapped__():
        script = ScriptDirectory(str(Path(__file__).parents[1] / "alembic"))
        with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            script.get_revision("20261019_0038").module.upgrade()
        yield db


@pytest.fixture
def case(engine):
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        source = ListingSource(source_type="manual", name="SPEC048 synthetic")
        prop = Property(
            name="SPEC048 property",
            property_type="hdb_block",
            address="Coarse test area",
            latitude=1.3,
            longitude=103.8,
        )
        listing = Listing(
            unit=Unit(property=prop),
            source=source,
            external_listing_id=uuid4().hex,
            listing_type="room",
            status="active",
            publication_status="published",
            published_at=now,
            observations=[
                ListingObservation(
                    observed_at=now,
                    title="NOT REAL SPEC048",
                    currency="SGD",
                    asking_rent=1200,
                    normalization_rule_set_version="spec-002-v1",
                    normalization_metadata={"fields": {}},
                    source_provenance="approved",
                )
            ],
        )
        session.add(listing)
        session.flush()
        return SimpleNamespace(
            engine=engine, property_id=prop.id, listing_id=listing.id
        )


def precise(session, case):
    return EnrichmentService(session).correct_property(
        case.property_id,
        ManualGeoCorrection(
            standardized_address="SPEC048 audited synthetic",
            latitude=1.3,
            longitude=103.8,
            reason="Explicit synthetic UAT geo fixture",
        ),
        actor="test-admin",
    )


def payload(
    *, version=None, status="complete", name="甲中心", latitude=1.3001, expires=None
):
    now = datetime.now(UTC)
    return PlaceSnapshotInput(
        provider="data.gov.sg",
        dataset_key="hawker-centres",
        snapshot_version=version or uuid4().hex,
        status=status,
        covered_categories=["hawker"],
        source_updated_at=now,
        expires_at=expires or now + timedelta(days=1),
        records=[]
        if status == "failed"
        else [
            PlaceRecordInput(
                provider_place_id="test-place",
                category="hawker",
                name=name,
                latitude=latitude,
                longitude=103.8,
            )
        ],
        error_code="provider_down" if status == "failed" else None,
    )


def test_revision_append_and_ambiguous_revokes_current_coords(case):
    with Session(case.engine) as session, session.begin():
        original = precise(session, case)
        provider = Mock()
        provider.resolve.return_value = AddressResolution(
            query_text="Test area", precision="area", ambiguous=True
        )
        current = EnrichmentService(session).resolve_property(
            case.property_id, provider
        )
        assert current.revision == original.revision + 1 and not original.is_current
        assert original.latitude is not None and current.latitude is None
        assert session.get(Property, case.property_id).latitude is None
        with pytest.raises(EnrichmentConflictError):
            EnrichmentService(session).recompute_listing(case.listing_id)


def test_circle_excludes_unproven_coords_and_uses_current_fact_not_projection(case):
    request = ListingSearchRequest(
        geo_circle=GeoCircle(latitude=1.3, longitude=103.8, radius_m=500), limit=50
    )
    with Session(case.engine) as session, session.begin():
        assert case.listing_id not in {
            r.listing_id for r in search_listings(session, request).listings
        }
        fact = precise(session, case)
        assert case.listing_id in {
            r.listing_id for r in search_listings(session, request).listings
        }
        # Deliberately stale projection must not be used by spatial recall.
        session.execute(
            text(
                "update listing_search_documents set latitude=1.48,longitude=104.0 where listing_id=:id"
            ),
            {"id": case.listing_id},
        )
        assert case.listing_id in {
            r.listing_id for r in search_listings(session, request).listings
        }
        fact.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.flush()
        assert case.listing_id not in {
            r.listing_id for r in search_listings(session, request).listings
        }


def test_partial_failed_do_not_replace_complete_or_clear_stale(case):
    with Session(case.engine) as session, session.begin():
        service = EnrichmentService(session)
        precise(session, case)
        complete = service.sync_snapshot(payload())
        initial = service.recompute_listing(case.listing_id)
        assert initial.counts["hawker"] == 1 and "supermarket" not in initial.counts
        partial = service.sync_snapshot(
            payload(status="partial", latitude=1.49, name="乙中心")
        )
        assert partial.id != complete.id
        after = service.recompute_listing(case.listing_id)
        assert (
            after.stale
            and after.counts == initial.counts
            and after.place_snapshot_versions["hawker"] == complete.snapshot_version
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(PlaceSnapshotFeature)
                .where(PlaceSnapshotFeature.snapshot_id == complete.id)
            )
            == 1
        )
        service.sync_snapshot(payload(status="failed"))
        assert (
            service.recompute_listing(case.listing_id).failure_code == "provider_down"
        )
        assert service.dataset_health()[0]["status"] == "stale"


def test_snapshot_metadata_conflict_and_exact_replay(case):
    with Session(case.engine) as session, session.begin():
        service = EnrichmentService(session)
        first = payload()
        snapshot = service.sync_snapshot(first)
        assert service.sync_snapshot(first).id == snapshot.id
        changed = first.model_copy(update={"status": "partial"})
        with pytest.raises(EnrichmentConflictError):
            service.sync_snapshot(changed)
        with pytest.raises(EnrichmentConflictError):
            service.sync_snapshot(
                first.model_copy(
                    update={"expires_at": first.expires_at + timedelta(hours=1)}
                )
            )


def test_features_append_only_and_new_complete_controls_zero(case):
    with Session(case.engine) as session, session.begin():
        service = EnrichmentService(session)
        precise(session, case)
        first = service.sync_snapshot(payload())
        second = service.sync_snapshot(payload(latitude=1.49))
        summary = service.recompute_listing(case.listing_id)
        assert (
            summary.counts["hawker"] == 0
            and summary.place_snapshot_versions["hawker"] == second.snapshot_version
        )
        assert summary.expires_at <= second.expires_at
        with pytest.raises(DBAPIError), session.begin_nested():
            session.execute(
                text(
                    "UPDATE place_snapshot_features SET name='tampered' WHERE snapshot_id=:id"
                ),
                {"id": first.id},
            )


def test_official_failure_is_saved_and_preserves_summary(case):
    with Session(case.engine) as session, session.begin():
        service = EnrichmentService(session)
        precise(session, case)
        service.sync_snapshot(payload())
        before = service.recompute_listing(case.listing_id).counts.copy()
        provider = Mock()
        provider.fetch.side_effect = OfficialPlaceError("unavailable")
        failed = service.sync_official("hawker-centres", provider)
        assert failed.status == "failed"
        assert service.recompute_listing(case.listing_id).counts == before
        assert service.listing_payload(case.listing_id)["amenities"]["stale"]


def test_expired_geo_is_unusable_in_payload_and_amenity_recompute(case):
    with Session(case.engine) as session, session.begin():
        fact = precise(session, case)
        fact.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.flush()
        assert not EnrichmentService(session).listing_payload(case.listing_id)[
            "geo_fact"
        ]["usable"]
        with pytest.raises(EnrichmentConflictError):
            EnrichmentService(session).recompute_listing(case.listing_id)
