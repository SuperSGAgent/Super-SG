from __future__ import annotations

import hashlib
import json
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from api.enrichment.domain import (
    ALL_PLACE_CATEGORIES,
    AddressResolution,
    ManualGeoCorrection,
    PlaceSnapshotInput,
)
from api.enrichment.geo_evidence import usable_geo_fact
from api.enrichment.official_places import OfficialPlaceError, OfficialPlaceProvider
from api.enrichment.providers import AddressProvider
from api.enrichment.registry import DATASETS
from api.persistence.models import (
    GeoProviderSnapshot,
    Listing,
    ListingAmenitySummary,
    PlaceSnapshotFeature,
    Property,
    PropertyGeoFact,
)


class EnrichmentNotFoundError(LookupError):
    code = "ENRICHMENT.NOT_FOUND"


class EnrichmentConflictError(RuntimeError):
    code = "ENRICHMENT.CONFLICT"


APPROVED_PLACE_DATASETS = {
    identity: (definition.category, definition.licence_url)
    for identity, definition in DATASETS.items()
}


def _now() -> datetime:
    return datetime.now(UTC)


def _canonical_key(category: str, name: str, latitude: float, longitude: float) -> str:
    normalized_name = " ".join(
        "".join(
            c if c.isalnum() else " "
            for c in unicodedata.normalize("NFKC", name).casefold()
        ).split()
    )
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
        self.session.refresh(property_record, with_for_update=True)
        current_query = (
            property_record.postal_code
            or property_record.address
            or property_record.name
        )
        if current_query != query:
            raise EnrichmentConflictError("property query changed during resolution")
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
        # Lock the parent even on the first fact; locking a missing child is insufficient.
        self.session.scalar(
            select(Property).where(Property.id == property_record.id).with_for_update()
        )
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
            is_current=True,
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
        if usable_geo_fact(fact):
            property_record.address = (
                resolution.standardized_address or property_record.address
            )
            property_record.postal_code = (
                resolution.postal_code or property_record.postal_code
            )
            property_record.latitude = Decimal(str(resolution.latitude))
            property_record.longitude = Decimal(str(resolution.longitude))
        else:
            property_record.latitude = None
            property_record.longitude = None
        self.session.flush()
        from api.services.public_enrichment import geo_confirmed

        geo_confirmed(self.session, property_record.id)
        return fact

    def sync_official(
        self, dataset_key: str, provider: OfficialPlaceProvider
    ) -> GeoProviderSnapshot:
        definition = DATASETS.get(("data.gov.sg", dataset_key))
        if definition is None:
            raise EnrichmentConflictError("official dataset is not enabled")
        locked = self.session.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
            {"key": f"poi:{definition.provider}:{definition.key}"},
        )
        if not locked:
            raise EnrichmentConflictError("official dataset sync is already running")
        try:
            payload = provider.fetch(definition)
        except OfficialPlaceError:
            payload = PlaceSnapshotInput(
                provider=definition.provider,
                dataset_key=definition.key,
                snapshot_version="failed:" + uuid.uuid4().hex,
                status="failed",
                covered_categories=[definition.category],
                expires_at=_now() + timedelta(hours=1),
                error_code=OfficialPlaceError.code,
            )
        return self.sync_snapshot(payload)

    def sync_snapshot(self, payload: PlaceSnapshotInput) -> GeoProviderSnapshot:
        definition = DATASETS.get((payload.provider, payload.dataset_key))
        if definition is None:
            raise EnrichmentConflictError("provider dataset is not registered")
        covered = {item.value for item in payload.covered_categories}
        if covered != {definition.category} or any(
            item.category.value != definition.category for item in payload.records
        ):
            raise EnrichmentConflictError(
                "snapshot coverage does not match registered dataset"
            )
        now = _now()
        if payload.status == "complete" and (
            payload.source_updated_at is None
            or payload.expires_at <= now
            or payload.expires_at > now + timedelta(days=definition.fetch_ttl_days)
            or payload.expires_at
            > payload.source_updated_at + timedelta(days=definition.source_max_age_days)
            or payload.source_updated_at > now + timedelta(minutes=5)
            or payload.source_updated_at
            < now - timedelta(days=definition.source_max_age_days)
        ):
            raise EnrichmentConflictError(
                "complete snapshot requires fresh dated coverage"
            )
        if len({item.provider_place_id for item in payload.records}) != len(
            payload.records
        ):
            raise EnrichmentConflictError("duplicate provider identity")
        material = payload.model_dump(mode="json")
        material["records"] = sorted(
            material["records"], key=lambda row: row["provider_place_id"]
        )
        material["import_policy"] = definition.policy_version
        checksum = hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        # Serialize source promotion and idempotency without deleting legacy records.
        self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"poi:{payload.provider}:{payload.dataset_key}"},
        )
        existing = self.session.scalar(
            select(GeoProviderSnapshot).where(
                GeoProviderSnapshot.provider == payload.provider,
                GeoProviderSnapshot.dataset_key == payload.dataset_key,
                GeoProviderSnapshot.snapshot_version == payload.snapshot_version,
            )
        )
        if existing:
            if existing.checksum != checksum:
                raise EnrichmentConflictError(
                    "snapshot version has different content or metadata"
                )
            return existing
        snapshot = GeoProviderSnapshot(
            provider=payload.provider,
            dataset_key=payload.dataset_key,
            snapshot_version=payload.snapshot_version,
            status=payload.status,
            coverage={
                "categories": sorted(covered),
                "record_count": len(payload.records),
                "usable_count": sum(item.usable for item in payload.records),
                "features_version": definition.policy_version,
                "source_checksum": payload.source_checksum,
                "source_release_at": payload.source_release_at.isoformat()
                if payload.source_release_at
                else None,
            },
            terms={
                "url": definition.licence_url,
                "source_url": definition.url,
                "name": definition.name,
                "retention": definition.retention,
                "deletion": definition.deletion,
            },
            checksum=checksum,
            source_updated_at=payload.source_updated_at,
            fetched_at=now,
            expires_at=payload.expires_at,
            error_code=payload.error_code,
        )
        self.session.add(snapshot)
        self.session.flush()
        for item in payload.records:
            self.session.add(
                PlaceSnapshotFeature(
                    snapshot_id=snapshot.id,
                    provider_place_id=item.provider_place_id,
                    canonical_key=_canonical_key(
                        item.category.value, item.name, item.latitude, item.longitude
                    ),
                    category=item.category.value,
                    name=item.name,
                    latitude=Decimal(str(item.latitude)),
                    longitude=Decimal(str(item.longitude)),
                    source_updated_at=item.source_updated_at,
                    usable=item.usable,
                    raw_attributes=item.raw_attributes,
                )
            )
        self.session.execute(
            update(ListingAmenitySummary).values(
                stale=True,
                coverage_status="stale",
                failure_code=payload.error_code
                if payload.status == "failed"
                else ("partial_snapshot" if payload.status == "partial" else None),
                updated_at=now,
            )
        )
        self.session.flush()
        if snapshot.status == "complete":
            from api.services.public_enrichment import snapshot_changed

            snapshot_changed(self.session)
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
        if not usable_geo_fact(fact, property_record=property_record):
            raise EnrichmentConflictError("property has no precise current geo fact")
        now = _now()
        states = self.dataset_health()
        latest_by_category: dict[str, GeoProviderSnapshot] = {}
        failure_code = None
        for state in states:
            if state["usable_snapshot_id"]:
                latest_by_category[state["category"]] = self.session.get(
                    GeoProviderSnapshot, uuid.UUID(state["usable_snapshot_id"])
                )
            if state["status"] in {"stale", "failed", "partial", "expired"}:
                failure_code = state["failure_code"] or state["status"]
        previous = self.session.scalar(
            select(ListingAmenitySummary).where(
                ListingAmenitySummary.listing_id == listing.id
            )
        )
        if (
            previous is not None
            and previous.geo_revision == fact.revision
            and (failure_code or not latest_by_category)
        ):
            previous.stale = True
            previous.coverage_status = "stale"
            previous.failure_code = failure_code or "coverage_unavailable"
            self.session.flush()
            return previous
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
                    FROM place_snapshot_features
                    WHERE usable AND snapshot_id=:snapshot_id AND category=:category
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
                        "snapshot_id": latest_by_category[category].id,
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
            "coverage_status": "stale"
            if failure_code
            else (
                "complete" if not unknown else ("partial" if covered else "unavailable")
            ),
            "straight_line_method": "postgis_geography_wgs84",
            "walking_distance_status": "not_calculated",
            "computed_at": now,
            "expires_at": min(
                [
                    now + timedelta(days=7),
                    fact.expires_at,
                    *[row.expires_at for row in latest_by_category.values()],
                ]
            ),
            "stale": bool(failure_code),
            "failure_code": failure_code,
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
        amenities = self._summary_payload(summary) if summary else None
        if amenities is not None and (
            summary.expires_at <= _now()
            or not usable_geo_fact(fact, property_record=property_record)
            or summary.geo_revision != fact.revision
        ):
            amenities.update(
                stale=True,
                coverage_status="stale",
                failure_code="geo_or_summary_expired",
            )
        return {
            "listing_id": str(listing.id),
            "property_id": str(property_record.id),
            "geo_fact": self._fact_payload(fact, property_record=property_record)
            if fact
            else None,
            "amenities": amenities,
        }

    def dataset_health(self) -> list[dict[str, Any]]:
        now = _now()
        all_snapshots = self.session.scalars(select(GeoProviderSnapshot)).all()
        result = []
        for identity, definition in DATASETS.items():
            attempts = [
                row
                for row in all_snapshots
                if (row.provider, row.dataset_key) == identity
            ]
            latest = max(attempts, key=lambda row: row.fetched_at) if attempts else None
            complete = [
                row
                for row in attempts
                if row.status == "complete"
                and row.coverage.get("features_version") == definition.policy_version
            ]
            current = (
                max(
                    complete,
                    key=lambda row: (
                        row.source_updated_at or row.fetched_at,
                        row.fetched_at,
                    ),
                )
                if complete
                else None
            )
            usable = (
                current is not None
                and current.expires_at > now
                and current.source_updated_at is not None
                and current.source_updated_at
                >= now - timedelta(days=definition.source_max_age_days)
            )
            status = (
                "unavailable" if current is None else ("fresh" if usable else "expired")
            )
            if latest is not None and latest.status != "complete":
                status = latest.status if current is None else "stale"
            result.append(
                {
                    "provider": definition.provider,
                    "dataset_key": definition.key,
                    "category": definition.category,
                    "dataset_id": definition.dataset_id,
                    "name": definition.name,
                    "source_url": definition.url,
                    "licence_url": definition.licence_url,
                    "attribution": f"Contains information from {definition.name}, accessed on {current.fetched_at.astimezone(ZoneInfo('Asia/Singapore')).date() if current else 'not yet fetched'}, from data.gov.sg, under Singapore Open Data Licence 1.0.",
                    "status": status,
                    "latest_attempt_status": latest.status if latest else None,
                    "failure_code": latest.error_code if latest else None,
                    "usable_snapshot_id": str(current.id) if usable else None,
                    "snapshot_version": current.snapshot_version if current else None,
                    "checksum": current.checksum if current else None,
                    "source_updated_at": current.source_updated_at if current else None,
                    "fetched_at": current.fetched_at if current else None,
                    "expires_at": current.expires_at if current else None,
                    "record_count": current.coverage.get("record_count")
                    if current
                    else None,
                    "usable_count": current.coverage.get("usable_count")
                    if current
                    else None,
                }
            )
        return result

    @staticmethod
    def _fact_payload(
        fact: PropertyGeoFact, *, property_record: Property | None = None
    ) -> dict[str, Any]:
        return {
            "id": str(fact.id),
            "revision": fact.revision,
            "query_text": fact.query_text,
            "standardized_address": fact.standardized_address,
            "postal_code": fact.postal_code,
            "latitude": float(fact.latitude) if fact.latitude is not None else None,
            "longitude": float(fact.longitude) if fact.longitude is not None else None,
            "precision": fact.precision,
            "usable": usable_geo_fact(fact, property_record=property_record),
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
            "geo_revision": summary.geo_revision,
            "place_snapshot_versions": summary.place_snapshot_versions,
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
