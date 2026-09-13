from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import ClassVar, Protocol
from urllib.parse import urlencode
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class PropertyTypeResolution:
    property_type: str
    source: str
    matched_address: str
    confidence: float


class PropertyTypeResolver(Protocol):
    def resolve(self, text: str) -> PropertyTypeResolution | None: ...


class HdbPropertyResolver:
    """Resolve HDB blocks against HDB's official open property dataset."""

    _endpoint = "https://data.gov.sg/api/action/datastore_search"
    _resource_id = "d_17f5382f26140b1fdae0ba2ef6239d2f"
    _onemap_endpoint = "https://www.onemap.gov.sg/api/common/elastic/search"
    _block = re.compile(
        r"(?:\b(?:blk|block)\s*|大牌\s*|组屋\s*)(\d{1,4}[A-Za-z]?)(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    _postal = re.compile(r"(?<!\d)(\d{6})(?!\d)")
    _localities: ClassVar[dict[str, str]] = {
        "宏茂桥": "ANG MO KIO",
        "ang mo kio": "ANG MO KIO",
        "淡滨尼": "TAMPINES",
        "tampines": "TAMPINES",
        "义顺": "YISHUN",
        "yishun": "YISHUN",
        "碧山": "BISHAN",
        "bishan": "BISHAN",
        "大巴窑": "TOA PAYOH",
        "toa payoh": "TOA PAYOH",
        "榜鹅": "PUNGGOL",
        "punggol": "PUNGGOL",
        "盛港": "SENGKANG",
        "sengkang": "SENGKANG",
        "裕廊西": "JURONG WEST",
        "jurong west": "JURONG WEST",
        "蔡厝港": "CHOA CHU KANG",
        "choa chu kang": "CHOA CHU KANG",
        "后港": "HOUGANG",
        "hougang": "HOUGANG",
        "兀兰": "WOODLANDS",
        "woodlands": "WOODLANDS",
        "勿洛": "BEDOK",
        "bedok": "BEDOK",
        "红山": "BUKIT MERAH",
        "bukit merah": "BUKIT MERAH",
    }

    def __init__(self, *, timeout_seconds: float = 8.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._cache: dict[str, tuple[dict[str, object], ...]] = {}

    def resolve(self, text: str) -> PropertyTypeResolution | None:
        block_match = self._block.search(text)
        block = block_match.group(1).upper() if block_match else None
        locality = next(
            (value for marker, value in self._localities.items() if marker in text.lower()),
            None,
        )
        address_source = "data.gov.sg:hdb_property_information"
        street_hint: str | None = None
        if block is None and (postal_match := self._postal.search(text)):
            normalized = self._address_for_postal(postal_match.group(1))
            if normalized is not None:
                block, street_hint = normalized
                address_source += "+onemap_address_search"
        if block is None:
            return None
        records = self._records_for_block(block)
        if street_hint:
            records = tuple(
                record
                for record in records
                if street_hint in str(record.get("street") or "").upper()
                or str(record.get("street") or "").upper() in street_hint
            )
        if locality:
            records = tuple(
                record
                for record in records
                if locality in str(record.get("street") or "").upper()
            )
        if len(records) != 1:
            return None
        record = records[0]
        street = str(record.get("street") or "").strip()
        return PropertyTypeResolution(
            property_type="hdb_block",
            source=address_source,
            matched_address=f"BLK {block} {street}".strip(),
            confidence=0.99,
        )

    def _records_for_block(self, block: str) -> tuple[dict[str, object], ...]:
        if block in self._cache:
            return self._cache[block]
        query = urlencode(
            {
                "resource_id": self._resource_id,
                "limit": "100",
                "filters": json.dumps({"blk_no": block}),
            }
        )
        request = Request(
            f"{self._endpoint}?{query}",
            headers={"Accept": "application/json", "User-Agent": "Super-SG/1.0"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
            raw_records = payload.get("result", {}).get("records", [])
            records = tuple(item for item in raw_records if isinstance(item, dict))
        except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
            records = ()
        self._cache[block] = records
        return records

    def _address_for_postal(self, postal: str) -> tuple[str, str] | None:
        query = urlencode(
            {
                "searchVal": postal,
                "returnGeom": "N",
                "getAddrDetails": "Y",
                "pageNum": "1",
            }
        )
        request = Request(
            f"{self._onemap_endpoint}?{query}",
            headers={"Accept": "application/json", "User-Agent": "Super-SG/1.0"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
            results = payload.get("results") or []
            exact = next(
                (
                    item
                    for item in results
                    if isinstance(item, dict) and str(item.get("POSTAL")) == postal
                ),
                None,
            )
            block = str((exact or {}).get("BLK_NO") or "").strip().upper()
            street = str((exact or {}).get("ROAD_NAME") or "").strip().upper()
            return (block, street) if block and street else None
        except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
            return None
