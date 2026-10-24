from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from api.domain.listings import ListingCreate, ObservationCreate
from api.persistence.models import Listing, ListingObservation
from api.services.listings import create_listing


class RecordingSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.flush_count = 0

    def add(self, entity: object) -> None:
        self.added.append(entity)

    def flush(self) -> None:
        self.flush_count += 1
        for entity in self.added:
            if getattr(entity, "id", None) is None:
                entity.id = uuid4()

    def scalar(self, statement: object) -> object | None:
        del statement
        observations = [
            entity for entity in self.added if isinstance(entity, ListingObservation)
        ]
        return observations[-1] if observations else None


def test_listing_intake_keeps_identity_separate_and_caches_first_observation(monkeypatch) -> None:
    from api.services import evidence_projection
    projected = []
    monkeypatch.setattr(evidence_projection, "precompute", lambda session, listing_id: projected.append(listing_id))
    session = RecordingSession()
    source_id = uuid4()
    observation_data = ObservationCreate(
        observed_at=datetime.now(UTC),
        asking_rent=Decimal("4500.00"),
        currency="SGD",
        status="active",
    )

    listing = create_listing(
        session,  # type: ignore[arg-type]
        ListingCreate(source_id=source_id),
        observation_data,
    )

    observations = [
        item for item in session.added if isinstance(item, ListingObservation)
    ]
    assert isinstance(listing, Listing)
    assert projected == [listing.id]
    assert listing.unit_id is None
    assert listing.asking_rent == Decimal("4500.00")
    assert listing.status == "active"
    assert len(observations) == 1
    assert observations[0].listing_id == listing.id
    assert observations[0].asking_rent == listing.asking_rent


def test_listing_without_observation_has_no_invented_cache_state() -> None:
    session = RecordingSession()
    listing = create_listing(
        session,  # type: ignore[arg-type]
        ListingCreate(source_id=uuid4()),
    )

    assert listing.asking_rent is None
    assert listing.currency is None
    assert listing.available_from is None
    assert listing.status is None
