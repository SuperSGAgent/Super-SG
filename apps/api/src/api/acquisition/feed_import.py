from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import urlparse
from xml.etree import ElementTree

from api.acquisition.domain import (
    ContactData,
    ListingDetail,
    ListingSourceDetails,
    material_diff,
)
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.storage import ObjectStorage

PROPERTYGURU_RSS_URL = "https://www.propertyguru.com.sg/rss/rent"
PROPERTYGURU_TERMS_URL = "https://www.propertyguru.com.sg/customer-service/rss-terms"
PROPERTYGURU_PARSER_VERSION = "propertyguru-rss-v1"
MAX_RSS_BYTES = 2_000_000
MAX_RSS_ITEMS = 500


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if value:
            self.parts.append(value)

    @property
    def text(self) -> str:
        return "\n".join(self.parts)


@dataclass(frozen=True)
class PropertyGuruRssEntry:
    detail: ListingDetail
    raw_xml: bytes


class PropertyGuruRssParser:
    """Parse an administrator-supplied official RSS snapshot without web crawling."""

    allowed_hosts: ClassVar[set[str]] = {
        "propertyguru.com.sg",
        "www.propertyguru.com.sg",
    }

    def parse(self, content: bytes) -> tuple[PropertyGuruRssEntry, ...]:
        if not content or len(content) > MAX_RSS_BYTES:
            raise ValueError("RSS file must contain 1 byte to 2 MB")
        upper = content[:4096].upper()
        if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
            raise ValueError("DTD and entity declarations are not allowed")
        try:
            root = ElementTree.fromstring(content)
        except ElementTree.ParseError as exc:
            raise ValueError("RSS XML is malformed") from exc
        items = [node for node in root.iter() if self._local_name(node.tag) == "item"]
        if not items:
            raise ValueError("RSS feed contains no items")
        if len(items) > MAX_RSS_ITEMS:
            raise ValueError(f"RSS feed exceeds the {MAX_RSS_ITEMS}-item safety limit")
        entries: list[PropertyGuruRssEntry] = []
        for item in items:
            entries.append(
                PropertyGuruRssEntry(
                    detail=self._detail(item),
                    raw_xml=ElementTree.tostring(item, encoding="utf-8"),
                )
            )
        return tuple(entries)

    def _detail(self, item: ElementTree.Element) -> ListingDetail:
        fields = self._fields(item)
        title = self._first(fields, "title")
        link = self._first(fields, "link")
        if not title or not link:
            raise ValueError("every RSS item must include title and link")
        parsed_link = urlparse(link)
        if (
            parsed_link.scheme != "https"
            or parsed_link.hostname not in self.allowed_hosts
            or parsed_link.username
            or parsed_link.password
            or parsed_link.port
        ):
            raise ValueError(
                "RSS item link is outside the approved PropertyGuru origin"
            )

        description_html = self._first(fields, "description", "summary") or ""
        extractor = _TextExtractor()
        extractor.feed(description_html)
        description = extractor.text[:20_000] or None
        address = self._first(fields, "address", "location", "streetaddress")
        if not address:
            address = self._labeled_value(description or "", "address", "location")
        if not address:
            raise ValueError(f"RSS item {link} does not provide an address")
        published = self._date(self._first(fields, "pubdate", "published", "date"))
        text = " ".join(part for part in (title, description) if part)
        asking_rent = self._money(text)
        external_id = self._external_id(link, self._first(fields, "guid"))
        property_type = self._property_type(text)
        category = self._first(fields, "category")
        return ListingDetail(
            external_id=external_id,
            source_url=link,
            title=title[:300],
            address=address[:1000],
            asking_rent=asking_rent,
            property_type=property_type,
            source_published_at=published,
            description=description,
            source_details=ListingSourceDetails(
                category=category,
                property_type=property_type,
                labeled_fields={
                    "import_mode": "administrator_uploaded_official_rss",
                    "detail_page_crawled": "false",
                    "images_imported": "false",
                    "rss_terms": PROPERTYGURU_TERMS_URL,
                },
                fact_evidence={
                    "address": {"source": "official_rss"},
                    "asking_rent": {"source": "official_rss"}
                    if asking_rent is not None
                    else {"source": "not_provided"},
                },
            ),
            contact=ContactData(),
            evidence={"source": "PropertyGuru official RSS upload"},
        )

    @staticmethod
    def _local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower()

    def _fields(self, item: ElementTree.Element) -> dict[str, list[str]]:
        fields: dict[str, list[str]] = {}
        for child in item:
            value = "".join(child.itertext()).strip()
            if value:
                fields.setdefault(self._local_name(child.tag), []).append(value)
        return fields

    @staticmethod
    def _first(fields: dict[str, list[str]], *names: str) -> str | None:
        for name in names:
            if values := fields.get(name):
                return values[0].strip()
        return None

    @staticmethod
    def _labeled_value(text: str, *labels: str) -> str | None:
        for label in labels:
            match = re.search(
                rf"(?:^|\n){re.escape(label)}\s*[:：-]\s*([^\n]{{4,300}})",
                text,
                re.IGNORECASE,
            )
            if match:
                return match.group(1).strip()
        return None

    @staticmethod
    def _external_id(link: str, guid: str | None) -> str:
        if guid and not guid.lower().startswith(("http://", "https://")):
            return guid[:240]
        if match := re.search(r"(?:-|/)(\d{6,})(?:[/?#]|$)", link):
            return match.group(1)
        return "rss-" + hashlib.sha256(link.encode()).hexdigest()[:32]

    @staticmethod
    def _date(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"invalid RSS publication date: {value}") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @staticmethod
    def _money(text: str) -> Decimal | None:
        match = re.search(
            r"(?:S\$|SGD)\s*([0-9][0-9,]*(?:\.\d{1,2})?)", text, re.IGNORECASE
        )
        if not match:
            return None
        try:
            return Decimal(match.group(1).replace(",", ""))
        except InvalidOperation:
            return None

    @staticmethod
    def _property_type(text: str) -> str | None:
        lowered = text.lower()
        if "hdb" in lowered:
            return "hdb_block"
        if "condo" in lowered or "condominium" in lowered:
            return "condominium"
        if "apartment" in lowered or "studio" in lowered:
            return "apartment"
        if "landed" in lowered or "terrace" in lowered or "bungalow" in lowered:
            return "landed"
        return None


class PropertyGuruRssImportService:
    def __init__(
        self,
        repository: AcquisitionRepository,
        storage: ObjectStorage,
        *,
        bucket: str,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.bucket = bucket

    def import_feed(
        self, content: bytes, *, filename: str, requested_by: str
    ) -> dict[str, object]:
        entries = PropertyGuruRssParser().parse(content)
        source_id, job_id = self.repository.create_propertyguru_rss_import(
            requested_by=requested_by,
            filename=filename,
            item_count=len(entries),
        )
        created_count = 0
        unchanged_count = 0
        for entry in entries:
            detail = entry.detail
            raw_hash = hashlib.sha256(entry.raw_xml).hexdigest()
            raw = self.repository.known_stored_object(raw_hash, "application/rss+xml")
            if raw is None:
                raw = self.storage.put(
                    bucket=self.bucket,
                    path=f"raw/propertyguru-rss/{raw_hash}.xml",
                    content=entry.raw_xml,
                    content_type="application/rss+xml",
                )
            payload = detail.model_dump(mode="json", exclude={"contact", "images"})
            previous = self.repository.latest_payload(source_id, detail.external_id)
            _, created = self.repository.accept_revision(
                job_id=job_id,
                source_id=source_id,
                external_id=detail.external_id,
                source_url=detail.source_url,
                observed_at=datetime.now(UTC),
                raw=raw,
                parser_version=PROPERTYGURU_PARSER_VERSION,
                parsed_payload=payload,
                diff=material_diff(previous, payload),
                media=[],
                contact_payload=None,
            )
            created_count += int(created)
            unchanged_count += int(not created)
            self.repository.add_event(
                job_id,
                "item.accepted" if created else "item.unchanged",
                {
                    "external_id": detail.external_id,
                    "source_url": detail.source_url,
                    "evidence": "administrator_uploaded_official_rss",
                },
            )
        checkpoint = {
            "item_count": len(entries),
            "created_revision_count": created_count,
            "unchanged_count": unchanged_count,
            "coverage_complete": False,
            "coverage_termination": "rss_snapshot_not_full_inventory",
            "network_detail_fetches": 0,
            "media_kept_count": 0,
        }
        self.repository.complete_propertyguru_rss_import(job_id, checkpoint)
        result = self.repository.get_job(job_id)
        if result is None:
            raise RuntimeError("completed RSS import job disappeared")
        return result
