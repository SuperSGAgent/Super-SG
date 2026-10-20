from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from api.domain.workflows import (
    ToolParameterError,
    WorkflowPhase,
    validate_tool_proposal,
)
from api.enrichment.domain import ManualGeoCorrection, PlaceSnapshotInput
from api.enrichment.providers import AddressProviderError, OneMapAddressProvider
from api.services.enrichment import EnrichmentConflictError, EnrichmentService


def _response(results: list[dict[str, str]]) -> Mock:
    response = Mock(status_code=200)
    response.raise_for_status.return_value = None
    response.json.return_value = {"results": results, "found": len(results), "totalNumPages": 1, "pageNum": 1}
    return response


def test_onemap_exact_postal_is_precise() -> None:
    with patch(
        "api.enrichment.providers.httpx.get",
        return_value=_response(
            [
                {
                    "ADDRESS": "123 LORONG 1 TOA PAYOH SINGAPORE 310123",
                    "POSTAL": "310123",
                    "LATITUDE": "1.338000",
                    "LONGITUDE": "103.845000",
                }
            ]
        ),
    ):
        result = OneMapAddressProvider().resolve("310123")
    assert result.precision == "postal"
    assert result.ambiguous is False
    assert result.postal_code == "310123"


def test_onemap_multiple_area_results_remain_ambiguous() -> None:
    with patch(
        "api.enrichment.providers.httpx.get",
        return_value=_response(
            [
                {
                    "ADDRESS": "A",
                    "POSTAL": "310001",
                    "LATITUDE": "1.33",
                    "LONGITUDE": "103.84",
                },
                {
                    "ADDRESS": "B",
                    "POSTAL": "310002",
                    "LATITUDE": "1.34",
                    "LONGITUDE": "103.85",
                },
            ]
        ),
    ):
        result = OneMapAddressProvider().resolve("Toa Payoh")
    assert result.ambiguous is True
    assert result.latitude is None
    assert len(result.candidates) == 2


def test_onemap_single_area_result_does_not_publish_false_precision() -> None:
    with patch(
        "api.enrichment.providers.httpx.get",
        return_value=_response(
            [
                {
                    "ADDRESS": "LAKESIDE MRT STATION",
                    "POSTAL": "649810",
                    "LATITUDE": "1.344000",
                    "LONGITUDE": "103.720000",
                }
            ]
        ),
    ):
        result = OneMapAddressProvider().resolve("Lakeside")
    assert result.ambiguous is True
    assert result.latitude is None


def test_onemap_provider_failure_is_typed() -> None:
    with (
        patch("api.enrichment.providers.httpx.get", side_effect=ValueError("bad json")),
        pytest.raises(AddressProviderError),
    ):
        OneMapAddressProvider().resolve("Lakeside")


def test_manual_correction_requires_reason_and_singapore_coordinates() -> None:
    with pytest.raises(ValidationError):
        ManualGeoCorrection(
            standardized_address="123 Test Road",
            latitude=2.0,
            longitude=103.8,
            reason="short",
        )


def test_snapshot_has_no_arbitrary_source_url_or_unknown_category() -> None:
    payload = {
        "provider": "data.gov.sg",
        "dataset_key": "hawker-centres",
        "snapshot_version": "2026-09-14",
        "status": "complete",
        "covered_categories": ["hawker"],
        "expires_at": datetime.now(UTC) + timedelta(days=7),
        "records": [],
        "source_url": "https://attacker.invalid/payload",
    }
    with pytest.raises(ValidationError):
        PlaceSnapshotInput.model_validate(payload)
    payload.pop("source_url")
    payload["covered_categories"] = ["restaurant"]
    with pytest.raises(ValidationError):
        PlaceSnapshotInput.model_validate(payload)


def test_snapshot_source_provenance_is_server_registered() -> None:
    from api.services.enrichment import APPROVED_PLACE_DATASETS

    assert APPROVED_PLACE_DATASETS[("data.gov.sg", "hawker-centres")][0] == "hawker"
    assert ("lta-datamall", "bus-stops") not in APPROVED_PLACE_DATASETS


def test_unregistered_dataset_is_rejected_before_database_access() -> None:
    payload = PlaceSnapshotInput.model_validate(
        {
            "provider": "untrusted",
            "dataset_key": "places",
            "snapshot_version": "v1",
            "status": "complete",
            "covered_categories": ["hawker"],
            "expires_at": datetime.now(UTC) + timedelta(days=7),
            "records": [],
        }
    )
    with pytest.raises(EnrichmentConflictError):
        EnrichmentService(Mock()).sync_snapshot(payload)


def test_enrichment_tool_is_bounded_and_phase_gated() -> None:
    definition, parsed = validate_tool_proposal(
        name="listings.enrich_amenities",
        phase=WorkflowPhase.ENRICHING,
        permissions={"listing:search"},
        parameters={
            "listing_id": "11111111-1111-1111-1111-111111111111",
            "radius_m": 750,
        },
    )
    assert definition.execution_mode == "async"
    assert parsed.radius_m == 750
    with pytest.raises(ToolParameterError):
        validate_tool_proposal(
            name="listings.enrich_amenities",
            phase=WorkflowPhase.ENRICHING,
            permissions={"listing:search"},
            parameters={
                "listing_id": "11111111-1111-1111-1111-111111111111",
                "radius_m": 750,
                "url": "https://attacker.invalid",
            },
        )


def test_active_chain_migration_contains_required_controls() -> None:
    migration = Path(
        "alembic/versions/20260914_0025_address_amenity_enrichment.py"
    ).read_text()
    assert 'down_revision: str | None = "20260914_0024"' in migration
    assert "geo_provider_snapshots" in migration
    assert "property_geo_facts" in migration
    assert "listing_amenity_summaries" in migration
    assert "invalidate_listing_amenities_for_property" in migration
    assert '_extension_schema("postgis")' in migration
