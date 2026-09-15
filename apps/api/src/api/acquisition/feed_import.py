from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

from api.acquisition.domain import (
    ContactData,
    ListingDetail,
    ListingSourceDetails,
    material_diff,
)
from api.acquisition.repository import AcquisitionRepository
from api.acquisition.storage import ObjectStorage

NINETYNINE_TERMS_URL = "https://www.99.co/terms"
NINETYNINE_PARSER_VERSION = "99co-authorized-v1"
MAX_IMPORT_BYTES = 5_000_000
MAX_IMPORT_ITEMS = 500


@dataclass(frozen=True)
class Authorized99coEntry:
    detail: ListingDetail
    safe_evidence: bytes


class Authorized99coParser:
    """Parse a rights-cleared administrator snapshot without accessing 99.co."""

    allowed_hosts: ClassVar[set[str]] = {"99.co", "www.99.co"}
    required_fields: ClassVar[set[str]] = {"listing_url", "title", "address"}
    allowed_fields: ClassVar[set[str]] = {
        "external_id",
        "listing_url",
        "title",
        "address",
        "asking_rent",
        "currency",
        "property_type",
        "listing_type",
        "room_type",
        "bedrooms",
        "bathrooms",
        "area_sqft",
        "furnishing",
        "available_from",
        "availability_text",
        "max_occupants",
        "lease_term",
        "description",
        "postal_code",
        "source_updated_at",
        "source_published_at",
        "tags",
        "features",
        "tenant_requirements",
    }
    forbidden_fragments: ClassVar[tuple[str, ...]] = (
        "phone",
        "mobile",
        "email",
        "whatsapp",
        "wechat",
        "contact",
        "agent",
        "image",
        "photo",
        "media",
    )

    def parse(
        self, content: bytes, *, filename: str
    ) -> tuple[Authorized99coEntry, ...]:
        if not content or len(content) > MAX_IMPORT_BYTES:
            raise ValueError("import file must contain 1 byte to 5 MB")
        suffix = Path(filename).suffix.lower()
        if suffix == ".csv":
            rows = self._csv_rows(content)
        elif suffix == ".json":
            rows = self._json_rows(content)
        else:
            raise ValueError("authorized import must be a .csv or .json file")
        if not rows:
            raise ValueError("authorized import contains no listings")
        if len(rows) > MAX_IMPORT_ITEMS:
            raise ValueError(
                f"authorized import exceeds the {MAX_IMPORT_ITEMS}-item safety limit"
            )

        entries: list[Authorized99coEntry] = []
        seen: set[str] = set()
        for index, row in enumerate(rows, start=1):
            normalized = {str(key).strip().lower(): value for key, value in row.items()}
            self._validate_fields(normalized, index)
            detail = self._detail(normalized, index)
            if detail.external_id in seen:
                raise ValueError(
                    f"row {index} duplicates external_id {detail.external_id}"
                )
            seen.add(detail.external_id)
            safe = detail.model_dump(mode="json", exclude={"contact", "images"})
            entries.append(
                Authorized99coEntry(
                    detail=detail,
                    safe_evidence=json.dumps(
                        safe, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                    ).encode("utf-8"),
                )
            )
        return tuple(entries)

    @staticmethod
    def _csv_rows(content: bytes) -> list[dict[str, Any]]:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV must be UTF-8 encoded") from exc
        try:
            reader = csv.DictReader(io.StringIO(text))
            if reader.fieldnames is None:
                raise ValueError("CSV requires a header row")
            return [dict(row) for row in reader]
        except csv.Error as exc:
            raise ValueError("CSV is malformed") from exc

    @staticmethod
    def _json_rows(content: bytes) -> list[dict[str, Any]]:
        try:
            value = json.loads(content)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("JSON is malformed or not UTF-8") from exc
        if isinstance(value, dict):
            value = value.get("listings")
        if not isinstance(value, list) or not all(
            isinstance(item, dict) for item in value
        ):
            raise ValueError(
                'JSON must be an array of listing objects or {"listings": [...]}'
            )
        return value

    def _validate_fields(self, row: dict[str, Any], index: int) -> None:
        forbidden = sorted(
            key
            for key in row
            if any(fragment in key for fragment in self.forbidden_fragments)
        )
        if forbidden:
            raise ValueError(
                f"row {index} contains prohibited contact or media fields: {', '.join(forbidden)}"
            )
        unknown = sorted(set(row) - self.allowed_fields)
        if unknown:
            raise ValueError(
                f"row {index} contains unsupported fields: {', '.join(unknown)}"
            )
        missing = sorted(
            field for field in self.required_fields if not self._text(row.get(field))
        )
        if missing:
            raise ValueError(
                f"row {index} is missing required fields: {', '.join(missing)}"
            )

    def _detail(self, row: dict[str, Any], index: int) -> ListingDetail:
        url = self._text(row.get("listing_url")) or ""
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in self.allowed_hosts
            or parsed.username
            or parsed.password
            or parsed.port
        ):
            raise ValueError(
                f"row {index} listing_url must use the approved 99.co HTTPS origin"
            )
        external_id = self._text(row.get("external_id")) or self._external_id(url)
        description = self._privacy_safe_description(self._text(row.get("description")))
        property_type = self._enum(
            row.get("property_type"),
            {"condominium", "apartment", "hdb_block", "landed", "other"},
            "property_type",
            index,
        )
        listing_type = self._enum(
            row.get("listing_type"), {"whole_unit", "room"}, "listing_type", index
        )
        room_type = self._text(row.get("room_type"))
        labeled = {
            "import_mode": "administrator_uploaded_authorized_snapshot",
            "network_access": "false",
            "images_imported": "false",
            "contacts_imported": "false",
            "99co_terms": NINETYNINE_TERMS_URL,
        }
        for key in ("postal_code", "listing_type", "lease_term"):
            if value := self._text(row.get(key)):
                labeled[key] = value[:500]
        asking_rent = self._decimal(row.get("asking_rent"), "asking_rent", index)
        max_occupants = self._integer(row.get("max_occupants"), "max_occupants", index)
        availability_text = self._bounded(row.get("availability_text"), 120)
        furnishing = self._bounded(row.get("furnishing"), 120)
        currency = (self._text(row.get("currency")) or "SGD").upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"row {index} has invalid currency")
        return ListingDetail(
            external_id=external_id[:240],
            source_url=url,
            title=(self._text(row.get("title")) or "")[:300],
            address=(self._text(row.get("address")) or "")[:1000],
            asking_rent=asking_rent,
            currency=currency,
            bedrooms=self._integer(row.get("bedrooms"), "bedrooms", index),
            bathrooms=self._decimal(row.get("bathrooms"), "bathrooms", index),
            area_sqft=self._decimal(row.get("area_sqft"), "area_sqft", index),
            room_type=room_type[:120] if room_type else None,
            available_from=self._date(
                row.get("available_from"), "available_from", index
            ),
            property_type=property_type,
            availability_text=availability_text,
            max_occupants=max_occupants,
            furnishing=furnishing,
            source_published_at=self._datetime(
                row.get("source_published_at"), "source_published_at", index
            ),
            source_updated_at=self._datetime(
                row.get("source_updated_at"), "source_updated_at", index
            ),
            description=description[:20_000] if description else None,
            source_details=ListingSourceDetails(
                category=listing_type,
                tags=self._values(row.get("tags")),
                feature_codes=self._values(row.get("features")),
                tenant_requirement_codes=self._values(row.get("tenant_requirements")),
                labeled_fields=labeled,
                property_type=property_type,
                availability_text=availability_text,
                max_occupants=max_occupants,
                furnishing=furnishing,
                fact_evidence={
                    "address": {"source": "authorized_snapshot"},
                    "asking_rent": {"source": "authorized_snapshot"}
                    if asking_rent is not None
                    else {"source": "not_provided"},
                },
            ),
            contact=ContactData(),
            evidence={"source": "99.co authorized administrator snapshot"},
        )

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None or isinstance(value, (dict, list)):
            return None
        text = str(value).strip()
        return text or None

    @classmethod
    def _bounded(cls, value: Any, length: int) -> str | None:
        text = cls._text(value)
        return text[:length] if text else None

    @classmethod
    def _enum(cls, value: Any, allowed: set[str], name: str, index: int) -> str | None:
        text = cls._text(value)
        if not text:
            return None
        if text not in allowed:
            raise ValueError(f"row {index} has invalid {name}")
        return text

    @classmethod
    def _decimal(cls, value: Any, name: str, index: int) -> Decimal | None:
        text = cls._text(value)
        if not text:
            return None
        try:
            parsed = Decimal(text.replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"row {index} has invalid {name}") from exc
        if parsed < 0:
            raise ValueError(f"row {index} has invalid {name}")
        return parsed

    @classmethod
    def _integer(cls, value: Any, name: str, index: int) -> int | None:
        parsed = cls._decimal(value, name, index)
        if parsed is None:
            return None
        if parsed != parsed.to_integral_value() or parsed > 99:
            raise ValueError(f"row {index} has invalid {name}")
        return int(parsed)

    @classmethod
    def _date(cls, value: Any, name: str, index: int) -> date | None:
        text = cls._text(value)
        if not text:
            return None
        try:
            return date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"row {index} has invalid {name}; use YYYY-MM-DD") from exc

    @classmethod
    def _datetime(cls, value: Any, name: str, index: int) -> datetime | None:
        text = cls._text(value)
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"row {index} has invalid {name}; use ISO 8601") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @classmethod
    def _values(cls, value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        raw = value if isinstance(value, list) else re.split(r"[;|]", str(value))
        return tuple(dict.fromkeys(text for item in raw if (text := cls._text(item))))[
            :100
        ]

    @staticmethod
    def _external_id(url: str) -> str:
        if match := re.search(r"(?:-|/)(\d{5,})(?:[/?#]|$)", url):
            return match.group(1)
        return "99co-" + hashlib.sha256(url.encode()).hexdigest()[:32]

    @staticmethod
    def _privacy_safe_description(value: str | None) -> str | None:
        if not value:
            return None
        phone = re.compile(r"(?:\+?65[\s-]?)?[689]\d{3}[\s-]?\d{4}")
        email = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
        contact = re.compile(
            r"\b(?:whatsapp|wechat|contact|call|sms|agent)\b", re.IGNORECASE
        )
        lines = [
            line.strip()
            for line in re.split(r"[\r\n|]+", value)
            if line.strip()
            and not phone.search(line)
            and not email.search(line)
            and not contact.search(line)
        ]
        return "\n".join(lines) or None


class Authorized99coImportService:
    def __init__(
        self, repository: AcquisitionRepository, storage: ObjectStorage, *, bucket: str
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.bucket = bucket

    def import_file(
        self,
        content: bytes,
        *,
        filename: str,
        requested_by: str,
        authorization_reference: str,
    ) -> dict[str, object]:
        entries = Authorized99coParser().parse(content, filename=filename)
        source_id, job_id = self.repository.create_99co_authorized_import(
            requested_by=requested_by,
            filename=filename,
            item_count=len(entries),
            authorization_reference=authorization_reference,
        )
        created_count = 0
        unchanged_count = 0
        for entry in entries:
            detail = entry.detail
            raw_hash = hashlib.sha256(entry.safe_evidence).hexdigest()
            raw = self.repository.known_stored_object(raw_hash, "application/json")
            if raw is None:
                raw = self.storage.put(
                    bucket=self.bucket,
                    path=f"raw/99co-authorized/{raw_hash}.json",
                    content=entry.safe_evidence,
                    content_type="application/json",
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
                parser_version=NINETYNINE_PARSER_VERSION,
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
                    "evidence": "administrator_uploaded_authorized_snapshot",
                },
            )
        checkpoint = {
            "item_count": len(entries),
            "created_revision_count": created_count,
            "unchanged_count": unchanged_count,
            "coverage_complete": False,
            "coverage_termination": "authorized_snapshot_not_full_inventory",
            "network_detail_fetches": 0,
            "media_kept_count": 0,
            "contacts_kept_count": 0,
        }
        self.repository.complete_99co_authorized_import(job_id, checkpoint)
        result = self.repository.get_job(job_id)
        if result is None:
            raise RuntimeError("completed authorized import job disappeared")
        return result
