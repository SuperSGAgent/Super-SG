from pathlib import Path

from sqlalchemy.dialects import postgresql

from api.persistence.models import (
    Base,
    Listing,
    ListingObservation,
    ListingSource,
    Unit,
)


def test_distinct_domain_and_runtime_configuration_tables_exist() -> None:
    assert set(Base.metadata.tables) == {
        "properties",
        "units",
        "listing_sources",
        "listings",
        "listing_observations",
        "listing_media",
        "owner_listing_submissions",
        "listing_search_documents",
        "listing_evidence_projections",
        "owned_provider_results",
        "geo_provider_snapshots",
        "place_provider_records",
        "place_snapshot_features",
        "advisor_route_batches",
        "advisor_enrichment_outbox",
        "route_provider_calls",
        "property_geo_facts",
        "listing_amenity_summaries",
        "commute_destinations",
        "commute_route_cache",
        "route_provider_health",
        "shortlists",
        "llm_provider_configs",
        "llm_behavior_profiles",
        "llm_policy_profiles",
        "agent_releases",
        "agent_release_audit",
        "agent_evaluation_runs",
        "agent_rollouts",
        "agent_rollout_observations",
        "agent_runtime_controls",
        "admin_governance_audit",
        "service_heartbeats",
        "guest_account_claims",
        "user_tasks",
        "capability_task_states",
        "capability_turns",
        "secondhand_products",
        "renter_preference_memories",
        "listing_feedback_events",
        "rental_preference_turns",
        "rental_recommendation_snapshots",
        "rental_workflow_runs",
        "rental_workflow_events",
        "rental_workflow_tool_runs",
    }


def test_listing_unit_is_nullable_and_relationships_do_not_cascade_delete() -> None:
    assert Listing.__table__.c.unit_id.nullable
    assert Unit.__table__.c.property_id.nullable is False
    observation_fk = next(iter(ListingObservation.__table__.c.listing_id.foreign_keys))
    assert observation_fk.ondelete == "RESTRICT"


def test_unknown_claim_columns_have_no_defaults() -> None:
    for name in (
        "asking_rent",
        "currency",
        "available_from",
        "status",
        "bathrooms",
        "furnishing",
    ):
        column = ListingObservation.__table__.c[name]
        assert column.default is None
        assert column.server_default is None
        assert column.nullable


def test_postgresql_schema_compiles_with_partial_external_id_uniqueness() -> None:
    dialect = postgresql.dialect()
    indexes = {index.name: index for index in Listing.__table__.indexes}
    index = indexes["uq_listings_source_external_id"]
    assert index.unique
    assert (
        str(index.dialect_options["postgresql"]["where"].compile(dialect=dialect))
        == "external_listing_id IS NOT NULL"
    )


def test_listing_source_has_no_unapproved_natural_key() -> None:
    assert "uq_listing_sources_type_platform" not in {
        index.name for index in ListingSource.__table__.indexes
    }


def test_observation_ordering_matches_frozen_contract() -> None:
    index = next(
        index
        for index in ListingObservation.__table__.indexes
        if index.name == "ix_listing_observations_listing_order"
    )
    expressions = [
        str(expression).removeprefix("listing_observations.")
        for expression in index.expressions
    ]
    assert expressions == [
        "listing_id",
        "observed_at DESC",
        "created_at DESC",
        "id DESC",
    ]


def test_shortlist_revision_chains_from_normalization() -> None:
    revision_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260825_0003_shortlist.py"
    )
    source = revision_path.read_text()
    assert 'down_revision: str | None = "20260823_0002"' in source
    assert 'revision: str = "20260825_0003"' in source
    assert "shortlists" in source
    assert "uq_shortlists_user_listing" in source
    assert "ix_shortlists_user_id" in source
    assert "ON DELETE CASCADE" not in source


def test_shortlist_orphan_revision_drops_cascade_fk() -> None:
    revision_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20260826_0004_shortlist_orphan_rows.py"
    )
    source = revision_path.read_text()
    assert 'down_revision: str | None = "20260825_0003"' in source
    assert 'op.drop_constraint("shortlists_listing_id_fkey"' in source
    assert 'ondelete="CASCADE"' in source
