from pathlib import Path

from api.persistence.models import Listing

ROOT = Path(__file__).parents[1]


def source(path: str) -> str:
    return (ROOT / path).read_text()


def test_publication_migration_and_model_define_explicit_lifecycle() -> None:
    migration = source("alembic/versions/20260909_0006_admin_publication_workflow.py")
    assert "publication_status" in migration
    assert "('draft','published','archived')" in migration
    assert "published_by" in migration
    assert "published_at" in migration
    assert "manual_locked_fields" in migration
    assert Listing.publication_status.property.columns[0].nullable is False


def test_renter_search_fails_closed_to_published_listings() -> None:
    search = source("src/api/services/search.py")
    assert 'ListingSearchDocument.publication_status == "published"' in search
    assert 'ListingSearchDocument.lifecycle_status == "active"' in search


def test_approval_copies_media_and_marks_core_listing_draft() -> None:
    service = source("src/api/acquisition/service.py")
    assert "self.storage.copy(" in service
    assert 'f"listings/{normalized.identity.listing_id}/' in service
    assert "{item['sha256']}" in service
    assert "mark_listing_draft" in service
    assert service.index("self.storage.copy(") < service.index(
        "promote_listing_media(", service.index("class PromotionService")
    )


def test_publish_routes_require_reviewer_authorization() -> None:
    routes = source("src/api/acquisition/routes.py")
    assert '@router.get("/drafts")' in routes
    assert '@router.get("/listings")' in routes
    assert '@router.post("/drafts/{listing_id}/publish")' in routes
    assert "principal: Reviewer" in routes


def test_admin_listing_inventory_includes_lifecycle_media_and_latest_evidence() -> None:
    repository = source("src/api/acquisition/repository.py")
    assert "def list_core_listings(" in repository
    assert "l.publication_status=CAST(:publication_status AS text)" in repository
    assert "l.status=CAST(:listing_status AS text)" in repository
    assert "LEFT JOIN LATERAL" in repository
    assert "FROM listing_media media WHERE media.listing_id=l.id" in repository


def test_canonical_media_bucket_is_separate_from_private_staging() -> None:
    config = source("../../supabase/config.toml")
    assert "[storage.buckets.acquisition-staging]\npublic = false" in config
    assert "[storage.buckets.listing-media]\npublic = false" in config
