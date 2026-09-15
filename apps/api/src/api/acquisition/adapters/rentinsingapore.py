import html as html_module
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

from api.acquisition.adapters.shichengzufang import _Document
from api.acquisition.domain import (
    AcquisitionError,
    ContactData,
    DiscoveryPage,
    ImageReference,
    ListingDetail,
    ListingSourceDetails,
    SourceSnapshot,
)
from api.config import settings


class RentInSingaporeAdapter:
    """Low-frequency, local-only adapter for public RentInSingapore pages."""

    key = "rentinsingapore"
    adapter_version = "1.0.0"
    parser_version = "rentinsingapore-html-v2"
    allowed_domain = "rentinsingapore.com.sg"
    _listing_path = re.compile(r"^/ID(?P<id>[0-9]+)$")
    _page_path = re.compile(r"/page-(?P<page>[0-9]+)$")
    _phone = re.compile(r"(?<!\d)(?:\+?65[\s.-]*)?(?:\d[\s.-]*){8}(?!\d)")
    _contact_line = re.compile(
        r"\b(?:call|contact|sms|text|wa|whats?app|wechat|telegram)\b|来电|电话|微信",
        re.IGNORECASE,
    )

    def validate_snapshot(self, snapshot: SourceSnapshot) -> None:
        if settings.APP_ENV.strip().lower() not in {"local", "development", "test"}:
            raise AcquisitionError(
                "ADAPTER.LOCAL_ONLY",
                "RentInSingapore collection is enabled only for local learning",
            )
        if (
            snapshot.adapter_key != self.key
            or snapshot.allowed_domain != self.allowed_domain
        ):
            raise AcquisitionError(
                "ADAPTER.CONFIG_INVALID", "adapter key or domain is not allowlisted"
            )
        if (
            snapshot.adapter_version != self.adapter_version
            or snapshot.parser_version != self.parser_version
        ):
            raise AcquisitionError(
                "ADAPTER.VERSION_MISMATCH",
                "job version does not match installed adapter",
            )
        if snapshot.executor_mode != "http":
            raise AcquisitionError(
                "ADAPTER.EXECUTOR_UNSUPPORTED", "this adapter requires HTTP mode"
            )
        self.validate_url(snapshot.start_url)
        if urlparse(snapshot.start_url).path not in {
            "/properties-for-rent",
            "/rooms-for-rent",
        }:
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED",
                "start URL must be an approved public listing page",
            )

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != self.allowed_domain
            or parsed.username
            or parsed.password
            or parsed.port
            or parsed.query
            or parsed.fragment
        ):
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED", "URL is outside the approved public origin"
            )
        path = parsed.path.rstrip("/") or "/"
        if not (
            self._listing_path.fullmatch(path)
            or re.fullmatch(
                r"/(?:properties|rooms)-for-rent(?:/page-[1-9][0-9]*)?", path
            )
            or path.startswith("/uploads/picture/file/")
        ):
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED",
                "URL is outside the approved listing and media paths",
            )
        return url

    def discover(self, html: str, page_url: str) -> DiscoveryPage:
        self.validate_url(page_url)
        document = _Document()
        document.feed(html)
        listings: list[str] = []
        next_candidates: list[str] = []
        for attrs, _ in document.links:
            candidate = urljoin(page_url, attrs["href"])
            parsed = urlparse(candidate)
            if parsed.hostname != self.allowed_domain:
                continue
            if self._listing_path.fullmatch(parsed.path) and candidate not in listings:
                listings.append(self.validate_url(candidate))
            if (
                "next" in attrs.get("rel", "").lower().split()
                or "next" in attrs.get("class", "").lower().split()
            ):
                try:
                    next_candidates.append(self.validate_url(candidate))
                except AcquisitionError:
                    continue
        current = self._page_number(page_url)
        forward = sorted(
            (self._page_number(url), url)
            for url in set(next_candidates)
            if self._page_number(url) > current
        )
        return DiscoveryPage(
            listing_urls=tuple(listings),
            next_page_url=forward[0][1] if forward else None,
            pagination_anomaly=bool(next_candidates and not forward),
        )

    def extract(self, html: str, detail_url: str) -> ListingDetail:
        self.validate_url(detail_url)
        match = self._listing_path.fullmatch(urlparse(detail_url).path)
        if match is None:
            raise AcquisitionError(
                "ADAPTER.REQUIRED_FIELD_MISSING", "listing ID is missing"
            )
        document = _Document()
        document.feed(html)
        title = self._first_text(document, "room-name") or self._title(html)
        address = self._first_text(document, "room-street")
        price_text = self._first_text(document, "room-price") or ""
        if not title or not address:
            raise AcquisitionError(
                "ADAPTER.REQUIRED_FIELD_MISSING", "title or address selector is missing"
            )
        details = self._detail_items(html)
        description_raw = self._description(html)
        description, redacted = self._redact_description(description_raw)
        bedrooms = self._integer_detail(details, r"([0-9]+)\s+Bedrooms?")
        property_label = next(
            (
                item
                for item in details
                if item.lower() in {"hdb", "condo", "landed property", "apartment"}
            ),
            None,
        )
        property_type = {
            "hdb": "hdb_block",
            "condo": "condominium",
            "landed property": "landed",
            "apartment": "apartment",
        }.get((property_label or "").lower(), "other")
        tags = tuple(
            item for item in details if not item.lower().startswith("published on")
        )
        lower_tags = {tag.lower() for tag in tags}
        features = tuple(
            code
            for label, code in (
                ("furnished", "furnished"),
                ("air conditioning", "air_conditioning"),
                ("internet access", "internet_included"),
                ("cooking allowed", "cooking_allowed"),
                ("short term stay", "short_term"),
                ("long term stay", "long_term"),
            )
            if label in lower_tags
        )
        requirements = tuple(
            code
            for label, code in (
                ("female only", "female_only"),
                ("male only", "male_only"),
                ("any gender", "any_gender"),
                ("couples welcome", "couple_allowed"),
            )
            if label in lower_tags
        )
        category = "whole_unit" if bedrooms is not None else "room"
        room_type = next(
            (
                item
                for item in tags
                if item.lower() in {"single room", "shared room", "master room"}
            ),
            None,
        )
        published = self._published_at(details)
        available_from, availability_text = self._availability(description)
        bathrooms = self._decimal_from_text(
            description, r"([0-9]+(?:\.[0-9]+)?)\s*(?:bathrooms?|baths?)"
        )
        area_sqft = self._decimal_from_text(
            description, r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:sq\.?\s*ft|sqft)"
        )
        max_occupants = self._integer_from_text(
            description,
            r"(?:for|up to|maximum|max\.?)[^\n]{0,20}?([0-9]+)\s*(?:pax|persons?|people)",
        )
        mrt = self._mrt(description)
        postal_code = self._postal_code(description)
        if re.search(
            r"utilities?\s+(?:bills?\s+)?included|inclusive of utilities",
            description,
            re.IGNORECASE,
        ):
            features = tuple(dict.fromkeys((*features, "utilities_included")))
        images: list[ImageReference] = []
        seen: set[str] = set()
        for attrs in document.images:
            raw = attrs.get("data-srcset") or attrs.get("src") or ""
            candidate = raw.split()[0]
            if not candidate:
                continue
            candidate = urljoin(detail_url, candidate)
            try:
                self.validate_url(candidate)
            except AcquisitionError:
                continue
            if (
                "/uploads/picture/file/" in urlparse(candidate).path
                and candidate not in seen
            ):
                seen.add(candidate)
                images.append(ImageReference(url=candidate, position=len(images)))
        latitude = self._hidden_value(html, "js-gmap-lat")
        longitude = self._hidden_value(html, "js-gmap-lng")
        advertised_by = next(
            (item for item in tags if item.lower().startswith("advertised by")), None
        )
        furnishing = next(
            (
                item
                for item in tags
                if item.lower() in {"furnished", "partially furnished", "unfurnished"}
            ),
            None,
        )
        return ListingDetail(
            external_id=match.group("id"),
            source_url=detail_url,
            title=title,
            address=address,
            asking_rent=self._rent(price_text),
            bedrooms=bedrooms,
            bathrooms=bathrooms,
            area_sqft=area_sqft,
            room_type=room_type,
            available_from=available_from,
            property_type=property_type,
            availability_text=availability_text,
            max_occupants=max_occupants,
            furnishing=furnishing,
            source_published_at=published,
            description=description or None,
            source_details=ListingSourceDetails(
                category=category,
                mrt=mrt,
                tags=tags,
                feature_codes=features,
                tenant_requirement_codes=requirements,
                labeled_fields={
                    key: value
                    for key, value in {
                        "advertised_by": advertised_by,
                        "source_latitude": latitude,
                        "source_longitude": longitude,
                        "postal_code": postal_code,
                        "description_contact_redacted": str(redacted).lower(),
                    }.items()
                    if value
                },
                property_type=property_label,
                availability_text=availability_text,
                max_occupants=max_occupants,
                furnishing=furnishing,
                fact_evidence={
                    key: {"source": source, "value": value}
                    for key, source, value in (
                        (
                            "asking_rent",
                            "room-price",
                            str(self._rent(price_text) or ""),
                        ),
                        ("bedrooms", "room-details", str(bedrooms or "")),
                        ("property_type", "room-details", property_label or ""),
                        ("furnishing", "room-details", furnishing or ""),
                        (
                            "available_from",
                            "listing-description",
                            str(available_from or availability_text or ""),
                        ),
                    )
                    if value
                },
                policy_evidence={
                    code: ({"source": "room-details", "value": code},)
                    for code in (*features, *requirements)
                },
            ),
            images=tuple(images),
            contact=ContactData(),
            evidence={
                "source": "rentinsingapore_public_listing",
                "scope": "local_learning_only",
                "contacts": "not_collected",
            },
        )

    @staticmethod
    def _first_text(document: _Document, marker: str) -> str | None:
        values = document.texts(marker)
        return values[0].strip() if values and values[0].strip() else None

    @staticmethod
    def _title(html: str) -> str | None:
        match = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.IGNORECASE | re.DOTALL)
        if not match:
            return None
        value = " ".join(
            html_module.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split()
        )
        return value or None

    @staticmethod
    def _detail_items(html: str) -> tuple[str, ...]:
        block = re.search(
            r'class="[^"]*room-details[^"]*"[^>]*>(.*?)class="[^"]*room-location',
            html,
            re.IGNORECASE | re.DOTALL,
        )
        if not block:
            return ()
        return tuple(
            " ".join(html_module.unescape(re.sub(r"<[^>]+>", " ", item)).split())
            for item in re.findall(
                r"<li[^>]*>(.*?)</li>",
                block.group(1),
                re.IGNORECASE | re.DOTALL,
            )
            if " ".join(html_module.unescape(re.sub(r"<[^>]+>", " ", item)).split())
        )

    @staticmethod
    def _description(html: str) -> str:
        match = re.search(
            r'description-text="([^"]*)"', html, re.IGNORECASE | re.DOTALL
        )
        if not match:
            return ""
        return html_module.unescape(match.group(1)).strip().strip("'").strip()

    @classmethod
    def _redact_description(cls, value: str) -> tuple[str, bool]:
        redacted = False
        kept: list[str] = []
        for line in value.splitlines():
            if (
                cls._contact_line.search(line)
                and (cls._phone.search(line) or "@" in line)
            ) or re.search(r"https?://|www\.", line, re.IGNORECASE):
                redacted = True
                continue
            cleaned, count = cls._phone.subn("[contact redacted]", line)
            redacted = redacted or count > 0
            kept.append(cleaned)
        return "\n".join(line for line in kept if line.strip()).strip(), redacted

    @staticmethod
    def _rent(value: str) -> Decimal | None:
        match = re.search(
            r"(?:\$|SGD\s*)?([0-9][0-9,]*(?:\.[0-9]+)?)", value, re.IGNORECASE
        )
        return Decimal(match.group(1).replace(",", "")) if match else None

    @staticmethod
    def _integer_detail(details: tuple[str, ...], pattern: str) -> int | None:
        for item in details:
            match = re.search(pattern, item, re.IGNORECASE)
            if match:
                return int(match.group(1))
        return None

    @staticmethod
    def _integer_from_text(value: str, pattern: str) -> int | None:
        match = re.search(pattern, value, re.IGNORECASE)
        return int(match.group(1)) if match else None

    @staticmethod
    def _decimal_from_text(value: str, pattern: str) -> Decimal | None:
        match = re.search(pattern, value, re.IGNORECASE)
        return Decimal(match.group(1).replace(",", "")) if match else None

    @staticmethod
    def _availability(value: str) -> tuple[date | None, str | None]:
        match = re.search(
            r"available(?:\s+from)?\s+([0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4})",
            value,
            re.IGNORECASE,
        )
        if match:
            try:
                parsed = (
                    datetime.strptime(match.group(1), "%d %B %Y")
                    .replace(tzinfo=UTC)
                    .date()
                )
                return parsed, f"available from {parsed.isoformat()}"
            except ValueError:
                pass
        if re.search(r"available(?:\s+from)?\s+now", value, re.IGNORECASE):
            return None, "available now"
        return None, None

    @staticmethod
    def _mrt(value: str) -> str | None:
        match = re.search(
            r"(?:near(?:est)?|to)\s+([A-Za-z][A-Za-z ]{1,40}?)\s+MRT",
            value,
            re.IGNORECASE,
        )
        return " ".join(match.group(1).split()) if match else None

    @staticmethod
    def _postal_code(value: str) -> str | None:
        match = re.search(
            r"(?:Singapore\s+|S[’']?)([0-9]{6})(?![0-9])",
            value,
            re.IGNORECASE,
        )
        return match.group(1) if match else None

    @staticmethod
    def _published_at(details: tuple[str, ...]) -> datetime | None:
        for item in details:
            match = re.search(
                r"Published on\s+([0-9]{2}\.[0-9]{2}\.[0-9]{4})", item, re.IGNORECASE
            )
            if match:
                return (
                    datetime.strptime(match.group(1), "%d.%m.%Y")
                    .replace(tzinfo=ZoneInfo("Asia/Singapore"))
                    .astimezone(UTC)
                )
        return None

    @staticmethod
    def _hidden_value(html: str, marker: str) -> str | None:
        match = re.search(
            rf'class="[^"]*{re.escape(marker)}[^"]*"[^>]*value="([^"]+)"',
            html,
            re.IGNORECASE,
        )
        return html_module.unescape(match.group(1)).strip() if match else None

    @classmethod
    def _page_number(cls, url: str) -> int:
        match = cls._page_path.search(urlparse(url).path.rstrip("/"))
        return int(match.group("page")) if match else 1
