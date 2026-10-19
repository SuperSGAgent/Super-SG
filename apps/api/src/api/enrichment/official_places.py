"""Bounded official-data adapter. URLs and field allowlists are server owned."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from api.enrichment.domain import PlaceRecordInput, PlaceSnapshotInput
from api.enrichment.registry import HAWKER_DATASET, DatasetDefinition

MAX_BYTES = 2_000_000
MAX_FEATURES = 10_000


class OfficialPlaceError(RuntimeError):
    code = "ENRICHMENT.OFFICIAL_SOURCE_UNAVAILABLE"


def _datetime(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TypeError("missing source timestamp")
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("source timestamp requires timezone")
    return result


def parse_hawker_snapshot(raw: bytes, metadata: dict[str, Any]) -> PlaceSnapshotInput:
    definition = HAWKER_DATASET
    if (
        metadata.get("datasetId") != definition.dataset_id
        or metadata.get("format") != "GEOJSON"
    ):
        raise ValueError("unexpected official dataset")
    release = _datetime(metadata.get("lastUpdatedAt"))
    source_date = _datetime(metadata.get("coverageStart"))
    now = datetime.now(UTC)
    if release > now + timedelta(minutes=5) or source_date > now + timedelta(minutes=5):
        raise ValueError("future source timestamp")
    expires = min(
        release + timedelta(days=definition.fetch_ttl_days),
        source_date + timedelta(days=definition.source_max_age_days),
    )
    if expires <= now:
        raise ValueError("official source is stale")
    document = json.loads(raw)
    features = document.get("features") if isinstance(document, dict) else None
    if (
        not isinstance(document, dict)
        or document.get("type") != "FeatureCollection"
        or not isinstance(features, list)
        or not (0 < len(features) <= MAX_FEATURES)
    ):
        raise ValueError("invalid or empty complete GeoJSON")
    records = []
    seen = set()
    statuses = {
        "Existing",
        "Existing (new)",
        "Existing (replacement)",
        "Interim Centre",
        "Under Construction",
    }
    for feature in features:
        properties = feature.get("properties")
        geometry = feature.get("geometry")
        if (
            not isinstance(properties, dict)
            or not isinstance(geometry, dict)
            or geometry.get("type") != "Point"
        ):
            raise ValueError("invalid feature geometry")
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) != 2:
            raise ValueError("invalid coordinate pair")
        identity = str(properties.get("OBJECTID") or "")
        status = properties.get("STATUS")
        if not identity or identity in seen or status not in statuses:
            raise ValueError("duplicate identity or unknown operating status")
        seen.add(identity)
        updated = properties.get("FMEL_UPD_D")
        observed = (
            datetime.strptime(str(updated), "%Y%m%d%H%M%S").replace(
                tzinfo=ZoneInfo("Asia/Singapore")
            )
            if updated
            else None
        )
        records.append(
            PlaceRecordInput(
                provider_place_id=identity,
                category="hawker",
                name=properties.get("NAME"),
                longitude=coordinates[0],
                latitude=coordinates[1],
                usable=status != "Under Construction",
                source_updated_at=observed,
                raw_attributes={
                    key: properties.get(key) for key in definition.permitted_fields
                },
            )
        )
    checksum = hashlib.sha256(raw).hexdigest()
    version = hashlib.sha256(
        f"{definition.policy_version}|{release.isoformat()}|{source_date.isoformat()}|{checksum}".encode()
    ).hexdigest()
    return PlaceSnapshotInput(
        provider=definition.provider,
        dataset_key=definition.key,
        snapshot_version=version,
        status="complete",
        covered_categories=["hawker"],
        source_updated_at=source_date,
        source_release_at=release,
        expires_at=expires,
        records=records,
        source_checksum=checksum,
    )


class OfficialPlaceProvider:
    def __init__(self, *, timeout_seconds: float = 20.0) -> None:
        self.timeout_seconds = timeout_seconds

    def fetch(self, definition: DatasetDefinition) -> PlaceSnapshotInput:
        if definition != HAWKER_DATASET:
            raise OfficialPlaceError("dataset_not_enabled")
        deadline = time.monotonic() + self.timeout_seconds

        def read(client: httpx.Client, url: str) -> bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OfficialPlaceError("deadline")
            with client.stream("GET", url, timeout=min(8.0, remaining)) as response:
                response.raise_for_status()
                content = bytearray()
                for chunk in response.iter_bytes():
                    if (
                        time.monotonic() > deadline
                        or len(content) + len(chunk) > MAX_BYTES
                    ):
                        raise OfficialPlaceError("response_budget")
                    content.extend(chunk)
                return bytes(content)

        try:
            with httpx.Client(
                headers={"User-Agent": "Super-SG/1.0", "Accept": "application/json"},
                follow_redirects=False,
            ) as client:
                base = "https://api-open.data.gov.sg"
                metadata_url = (
                    f"{base}/v2/public/api/datasets/{definition.dataset_id}/metadata"
                )
                metadata_reply = json.loads(read(client, metadata_url))
                if metadata_reply.get("code") != 0:
                    raise ValueError("metadata_unavailable")
                metadata = metadata_reply["data"]
                reply = json.loads(
                    read(
                        client,
                        f"{base}/v1/public/api/datasets/{definition.dataset_id}/poll-download",
                    )
                )
                if reply.get("code") != 0:
                    raise ValueError("download_not_ready")
                download = reply["data"]["url"]
                parsed = urlsplit(download)
                if (
                    parsed.scheme != "https"
                    or parsed.hostname != "s3.ap-southeast-1.amazonaws.com"
                    or parsed.port not in (None, 443)
                    or parsed.username
                    or parsed.password
                    or parsed.path
                    != f"/blobs.data.gov.sg/{definition.dataset_id}.geojson"
                ):
                    raise ValueError("download_host_or_path_not_allowed")
                raw = read(client, download)
                final = json.loads(read(client, metadata_url))
                if final.get("code") != 0 or any(
                    final["data"].get(k) != metadata.get(k)
                    for k in ("lastUpdatedAt", "coverageStart", "datasetId")
                ):
                    raise ValueError("source_changed_during_download")
                return parse_hawker_snapshot(raw, metadata)
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            # Provider bodies and signed download URLs must not enter app logs.
            raise OfficialPlaceError(type(exc).__name__) from None
