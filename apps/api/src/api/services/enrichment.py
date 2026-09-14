from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from api.enrichment.domain import (
    ALL_PLACE_CATEGORIES,
    AddressResolution,
    ManualGeoCorrection,
    PlaceSnapshotInput,
)
from api.enrichment.providers import AddressProvider
from api.persistence.models import (
    GeoProviderSnapshot,
    Listing,
    ListingAmenitySummary,
    PlaceProviderRecord,
    Property,
    PropertyGeoFact,
)


class EnrichmentNotFoundError(LookupError):
    code = "ENRICHMENT.NOT_FOUND"


class EnrichmentConflictError(RuntimeError):
    code = "ENRICHMENT.CONFLICT"


APPROVED_PLACE_DATASETS: dict[tuple[str, str], tuple[str, str]] = {
    ("data.gov.sg", "hawker-centres"): (
        "hawker",
        "https://data.gov.sg/open-data-licence",
    ),
    ("data.gov.sg", "food-courts"): (
        "food_court",
        "https://data.gov.sg/open-data-licence",
    ),
    ("data.gov.sg", "supermarkets"): (
        "supermarket",
        "https://data.gov.sg/open-data-licence",
    ),
    ("lta-datamall", "mrt-entrances"): (
        "mrt_entrance",
        "https://datamall.lta.gov.sg/content/datamall/en/terms-and-conditions.html",
    ),
    ("lta-datamall", "bus-stops"): (
        "bus_stop",
        "https://datamall.lta.gov.sg/content/datamall/en/terms-and-conditions.html",
    ),
}


def _now() -> datetime:
    return datetime.now(UTC)


def _canonical_key(category: str, name: str, latitude: float, longitude: float) -> str:
    normalized_name = re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()
    material = f"{category}|{normalized_name}|{latitude:.5f}|{longitude:.5f}"
    return hashlib.sha256(material.encode()).hexdigest()


def _postgis_schema(session: Session) -> str:
    schema = session.scalar(
        text(
            """
            SELECT namespace.nspname FROM pg_extension extension
            JOIN pg_namespace namespace ON namespace.oid = extension.extnamespace
            WHERE extension.extname = 'postgis'
            """
        )
    )
    if not isinstance(schema, str) or not schema:
        raise RuntimeError("PostGIS extension is unavailable")
    return session.get_bind().dialect.identifier_preparer.quote(schema)


class EnrichmentService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def resolve_property(
        self, property_id: uuid.UUID, provider: AddressProvider
    ) -> PropertyGeoFact:
        property_record = self.session.get(Property, property_id)
        if property_record is None:
            raise EnrichmentNotFoundError
        query = (
            property_record.postal_code
            or property_record.address
            or property_record.name
        )
        resolution = provider.resolve(query)
        return self._append_geo_fact(property_record, resolution)

    def correct_property(
        self, property_id: uuid.UUID, correction: ManualGeoCorrection, *, actor: str
    ) -> PropertyGeoFact:
        property_record = self.session.get(Property, property_id)
        if property_record is None:
            raise EnrichmentNotFoundError
        resolution = AddressResolution(
            query_text=correction.standardized_address,
            standardized_address=correction.standardized_address,
            postal_code=correction.postal_code,
            latitude=correction.latitude,
            longitude=correction.longitude,
            precision="manual",
            confidence=1,
            ambiguous=False,
            candidates=[],
            provider="manual",
            provider_version="admin-v1",
        )
        return self._append_geo_fact(
            property_record,
            resolution,
            actor=actor,
            reason=correction.reason,
        )

    def _append_geo_fact(
        self,
        property_record: Property,
        resolution: AddressResolution,
        *,
        actor: str | None = None,
        reason: str | None = None,
    ) -> PropertyGeoFact:
        current = self.session.scalar(
            select(PropertyGeoFact)
            .where(
                PropertyGeoFact.property_id == property_record.id,
                PropertyGeoFact.is_current.is_(True),
            )
            .with_for_update()
        )
        revision = (current.revision if current else 0) + 1
        if current:
            current.is_current = False
        fact = PropertyGeoFact(
            property_id=property_record.id,
            revision=revision,
            query_text=resolution.query_text,
            standardized_address=resolution.standardized_address,
            postal_code=resolution.postal_code,
            latitude=resolution.latitude,
            longitude=resolution.longitude,
            precision=resolution.precision,
            provider=resolution.provider,
            provider_version=resolution.provider_version,
            confidence=resolution.confidence,
            ambiguous=resolution.ambiguous,
            candidates=[item.model_dump() for item in resolution.candidates],
            resolved_at=_now(),
            expires_at=_now() + timedelta(days=30 if actor is None else 3650),
            manual_actor=actor,
            manual_reason=reason,
        )
        self.session.add(fact)
        if not resolution.ambiguous and resolution.latitude is not None:
            property_record.address = (
                resolution.standardized_address or property_record.address
            )
            property_record.postal_code = (
                resolution.postal_code or property_record.postal_code
            )
            property_record.latitude = Decimal(str(resolution.latitude))
            property_record.longitude = Decimal(str(resolution.longitude))
        self.session.flush()
        return fact

    def sync_snapshot(self, payload: PlaceSnapshotInput) -> GeoProviderSnapshot:
        dataset = APPROVED_PLACE_DATASETS.get((payload.provider, payload.dataset_key))
        if dataset is None:
            raise EnrichmentConflictError("provider dataset is not registered")
        expected_category, terms_url = dataset
        covered = {item.value for item in payload.covered_categories}
        if covered != {expected_category}:
            raise EnrichmentConflictError(
                "snapshot coverage does not match registered dataset"
            )
        if any(item.category.value != expected_category for item in payload.records):
            raise EnrichmentConflictError(
                "record category does not match registered dataset"
            )
        material = [
            item.model_dump(mode="json")
            for item in sorted(payload.records, key=lambda row: row.provider_place_id)
        ]
        checksum = hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        existing = self.session.scalar(
            select(GeoProviderSnapshot).where(
                GeoProviderSnapshot.provider == payload.provider,
                GeoProviderSnapshot.dataset_key == payload.dataset_key,
                GeoProviderSnapshot.snapshot_version == payload.snapshot_version,
            )
        )
        if existing:
            if existing.checksum != checksum:
                raise EnrichmentConflictError("snapshot version has different content")
            return existing
        snapshot = GeoProviderSnapshot(
            provider=payload.provider,
            dataset_key=payload.dataset_key,
            snapshot_version=payload.snapshot_version,
            status=payload.status,
            coverage={
                "categories": [item.value for item in payload.covered_categories]
            },
            terms={"url": terms_url},
            checksum=checksum,
            source_updated_at=payload.source_updated_at,
            fetched_at=_now(),
            expires_at=payload.expires_at,
            error_code=payload.error_code,
        )
        self.session.add(snapshot)
        self.session.flush()
        if payload.status == "failed":
            self.session.execute(
                update(ListingAmenitySummary).values(
                    stale=True,
                    coverage_status="stale",
                    failure_code=payload.error_code,
                    updated_at=_now(),
                )
            )
            self.session.flush()
            return snapshot
        seen: set[str] = set()
        for item in payload.records:
            identity = item.provider_place_id
            if identity in seen:
                continue
            seen.add(identity)
            record = self.session.scalar(
                select(PlaceProviderRecord).where(
                    PlaceProviderRecord.provider == payload.provider,
                    PlaceProviderRecord.dataset_key == payload.dataset_key,
                    PlaceProviderRecord.provider_place_id == identity,
                )
            )
            values: dict[str, Any] = {
                "snapshot_id": snapshot.id,
                "canonical_key": _canonical_key(
                    item.category.value, item.name, item.latitude, item.longitude
                ),
                "category": item.category.value,
                "name": item.name,
                "latitude": Decimal(str(item.latitude)),
                "longitude": Decimal(str(item.longitude)),
                "source_updated_at": item.source_updated_at,
                "active": True,
                "raw_attributes": item.raw_attributes,
            }
            if record is None:
                record = PlaceProviderRecord(
                    provider=payload.provider,
                    dataset_key=payload.dataset_key,
                    provider_place_id=identity,
                    **values,
                )
                self.session.add(record)
            else:
                for key, value in values.items():
                    setattr(record, key, value)
        if payload.status == "complete":
            self.session.execute(
                update(PlaceProviderRecord)
                .where(
                    PlaceProviderRecord.provider == payload.provider,
                    PlaceProviderRecord.dataset_key == payload.dataset_key,
                    PlaceProviderRecord.provider_place_id.not_in(seen),
                )
                .values(active=False, updated_at=_now())
            )
            self.session.execute(
                update(ListingAmenitySummary).values(
                    stale=True, coverage_status="stale", updated_at=_now()
                )
            )
        self.session.flush()
        return snapshot

    def recompute_listing(
        self, listing_id: uuid.UUID, *, radius_m: int = 1000
    ) -> ListingAmenitySummary:
        listing = self.session.get(Listing, listing_id)
        if listing is None or listing.unit is None:
            raise EnrichmentNotFoundError
        property_record = listing.unit.property
        fact = self.session.scalar(
            select(PropertyGeoFact).where(
                PropertyGeoFact.property_id == property_record.id,
                PropertyGeoFact.is_current.is_(True),
            )
        )
        if fact is None or fact.ambiguous or fact.latitude is None:
            raise EnrichmentConflictError("property has no precise current geo fact")
        now = _now()
        snapshots = self.session.scalars(
            select(GeoProviderSnapshot).where(
                GeoProviderSnapshot.status == "complete",
                GeoProviderSnapshot.expires_at > now,
            )
        ).all()
        latest_by_category: dict[str, GeoProviderSnapshot] = {}
        for snapshot in sorted(snapshots, key=lambda row: row.fetched_at, reverse=True):
            for category in snapshot.coverage.get("categories", []):
                latest_by_category.setdefault(category, snapshot)
        covered = [
            category
            for category in ALL_PLACE_CATEGORIES
            if category in latest_by_category
        ]
        unknown = [
            category
            for category in ALL_PLACE_CATEGORIES
            if category not in latest_by_category
        ]
        postgis = _postgis_schema(self.session)
        counts: dict[str, int] = {}
        nearest: dict[str, Any] = {}
        for category in covered:
            rows = (
                self.session.execute(
                    text(
                        f"""
                    SELECT canonical_key, min(name) AS name,
                      min({postgis}.ST_Distance(location,
                        {postgis}.ST_SetSRID({postgis}.ST_MakePoint(:lon,:lat),4326)::{postgis}.geography)) AS distance_m
                    FROM place_provider_records
                    WHERE active AND category=:category
                      AND {postgis}.ST_DWithin(location,
                        {postgis}.ST_SetSRID({postgis}.ST_MakePoint(:lon,:lat),4326)::{postgis}.geography,
                        :radius)
                    GROUP BY canonical_key ORDER BY distance_m ASC
                    """
                    ),
                    {
                        "lon": fact.longitude,
                        "lat": fact.latitude,
                        "category": category,
                        "radius": radius_m,
                    },
                )
                .mappings()
                .all()
            )
            counts[category] = len(rows)
            nearest[category] = (
                {
                    "name": rows[0]["name"],
                    "distance_m": round(float(rows[0]["distance_m"]), 1),
                }
                if rows
                else None
            )
        summary = self.session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == listing.id
            )
        )
        values = {
            "property_id": property_record.id,
            "geo_fact_id": fact.id,
            "geo_revision": fact.revision,
            "place_snapshot_versions": {
                category: latest_by_category[category].snapshot_version
                for category in covered
            },
            "radius_m": radius_m,
            "counts": counts,
            "nearest": nearest,
            "covered_categories": covered,
            "unknown_categories": unknown,
            "coverage_status": "complete"
            if not unknown
            else ("partial" if covered else "unavailable"),
            "straight_line_method": "postgis_geography_wgs84",
            "walking_distance_status": "not_calculated",
            "computed_at": now,
            "expires_at": now + timedelta(days=7),
            "stale": False,
            "failure_code": None,
        }
        if summary is None:
            summary = ListingAmenitySummary(listing_id=listing.id, **values)
            self.session.add(summary)
        else:
            for key, value in values.items():
                setattr(summary, key, value)
        self.session.flush()
        return summary

    def listing_payload(self, listing_id: uuid.UUID) -> dict[str, Any]:
        listing = self.session.get(Listing, listing_id)
        if listing is None or listing.unit is None:
            raise EnrichmentNotFoundError
        property_record = listing.unit.property
        fact = self.session.scalar(
            select(PropertyGeoFact).where(
                PropertyGeoFact.property_id == property_record.id,
                PropertyGeoFact.is_current.is_(True),
            )
        )
        summary = self.session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == listing.id
            )
        )
        return {
            "listing_id": str(listing.id),
            "property_id": str(property_record.id),
            "geo_fact": self._fact_payload(fact) if fact else None,
            "amenities": self._summary_payload(summary) if summary else None,
        }

    @staticmethod
    def _fact_payload(fact: PropertyGeoFact) -> dict[str, Any]:
        return {
            "id": str(fact.id),
            "revision": fact.revision,
            "query_text": fact.query_text,
            "standardized_address": fact.standardized_address,
            "postal_code": fact.postal_code,
            "latitude": float(fact.latitude) if fact.latitude is not None else None,
            "longitude": float(fact.longitude) if fact.longitude is not None else None,
            "precision": fact.precision,
            "provider": fact.provider,
            "provider_version": fact.provider_version,
            "confidence": float(fact.confidence)
            if fact.confidence is not None
            else None,
            "ambiguous": fact.ambiguous,
            "candidates": fact.candidates,
            "resolved_at": fact.resolved_at,
            "expires_at": fact.expires_at,
            "manual_actor": fact.manual_actor,
            "manual_reason": fact.manual_reason,
        }

    @staticmethod
    def _summary_payload(summary: ListingAmenitySummary) -> dict[str, Any]:
        return {
            "radius_m": summary.radius_m,
            "counts": summary.counts,
            "nearest": summary.nearest,
            "covered_categories": summary.covered_categories,
            "unknown_categories": summary.unknown_categories,
            "coverage_status": summary.coverage_status,
            "straight_line_method": summary.straight_line_method,
            "walking_distance_status": summary.walking_distance_status,
            "computed_at": summary.computed_at.isoformat(),
            "expires_at": summary.expires_at.isoformat(),
            "stale": summary.stale,
            "failure_code": summary.failure_code,
        }
