import html as html_module
import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urlparse
from xml.etree import ElementTree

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


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            value = " ".join(data.split())
            if value:
                self.parts.append(value)


class HozukoAdapter:
    """Local, low-frequency adapter using Hozuko's published sitemap only."""

    key = "hozuko"
    adapter_version = "1.0.0"
    parser_version = "hozuko-html-v2"
    allowed_domain = "www.hozuko.com"
    media_domain = "imagedelivery.net"
    _sitemap_path = "/rental/sitemap/0.xml"
    _listing_path = re.compile(r"^/rental/(?P<slug>[a-z0-9-]+-[A-Za-z0-9]{9})/?$")
    _phone = re.compile(r"(?<!\d)(?:\+?65[\s.-]*)?(?:\d[\s.-]*){8}(?!\d)")
    _contact_line = re.compile(
        r"\b(?:call|contact|sms|text|wa|whats?app|wechat|telegram|email)\b|来电|电话|微信",
        re.IGNORECASE,
    )
    _contact_prompt = re.compile(
        r"\s*(?:[-–—•]\s*)?(?:please\s+)?contact\s+(?:me|us)"
        r"(?:\s+(?:for|to)\b[^.!?]*)?[.!?]?\s*$",
        re.IGNORECASE,
    )

    def validate_snapshot(self, snapshot: SourceSnapshot) -> None:
        if settings.APP_ENV.strip().lower() not in {"local", "development", "test"}:
            raise AcquisitionError(
                "ADAPTER.LOCAL_ONLY",
                "Hozuko collection is enabled only for local learning",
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
        if urlparse(snapshot.start_url).path != self._sitemap_path:
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED",
                "start URL must be the published rental sitemap",
            )
        self.validate_url(snapshot.start_url)

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port
            or parsed.query
            or parsed.fragment
        ):
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED", "URL is outside the approved public paths"
            )
        path = parsed.path.rstrip("/") or "/"
        if parsed.hostname == self.allowed_domain and (
            path == self._sitemap_path or self._listing_path.fullmatch(path)
        ):
            return url
        if parsed.hostname == self.media_domain and re.fullmatch(
            r"/qzi2x6v8_o62YNcM2XaYYg/[0-9a-f-]+/public", path
        ):
            return url
        raise AcquisitionError(
            "ADAPTER.URL_NOT_ALLOWED", "URL is outside the approved public paths"
        )

    def discover(self, xml: str, page_url: str) -> DiscoveryPage:
        self.validate_url(page_url)
        try:
            root = ElementTree.fromstring(xml)
        except ElementTree.ParseError as exc:
            raise AcquisitionError(
                "ADAPTER.INVALID_SITEMAP", "rental sitemap is not valid XML"
            ) from exc
        candidates: list[tuple[str, str]] = []
        for node in root.findall("{*}url"):
            loc = (node.findtext("{*}loc") or "").strip()
            modified = (node.findtext("{*}lastmod") or "").strip()
            try:
                self.validate_url(loc)
            except AcquisitionError:
                continue
            if self._listing_path.fullmatch(urlparse(loc).path.rstrip("/")):
                candidates.append((modified, loc))
        ordered = tuple(url for _modified, url in sorted(set(candidates), reverse=True))
        return DiscoveryPage(listing_urls=ordered)

    def extract(self, html: str, detail_url: str) -> ListingDetail:
        self.validate_url(detail_url)
        match = self._listing_path.fullmatch(urlparse(detail_url).path.rstrip("/"))
        if match is None:
            raise AcquisitionError(
                "ADAPTER.REQUIRED_FIELD_MISSING", "listing slug is missing"
            )
        listing = self._listing_json_ld(html)
        address_data = listing.get("about", {}).get("address", {})
        title = str(listing.get("name") or "").strip()
        address = str(address_data.get("streetAddress") or "").strip()
        if not title or not address:
            raise AcquisitionError(
                "ADAPTER.REQUIRED_FIELD_MISSING", "title or address is missing"
            )
        visible = self._visible_lines(html)
        description_raw = self._between(
            visible, "Description", "Location and Nearby Places"
        )
        description, redacted = self._redact_description(description_raw)
        offers = listing.get("offers") or {}
        about_type = str((listing.get("about") or {}).get("@type") or "")
        title_lower = title.lower()
        category = (
            "room"
            if about_type.lower() == "room" or " room " in f" {title_lower} "
            else "whole_unit"
        )
        room_type = next(
            (
                label
                for label in ("Master Room", "Common Room", "Shared Room")
                if label.lower() in title_lower
            ),
            None,
        )
        property_type_label = next(
            (
                label
                for label in ("HDB", "Condo", "Landed", "Apartment", "Studio")
                if label.lower() in title_lower
            ),
            None,
        )
        property_type = {
            "hdb": "hdb_block",
            "condo": "condominium",
            "landed": "landed",
            "apartment": "apartment",
            "studio": "apartment",
        }.get((property_type_label or "").lower(), "other")
        bedrooms = (
            self._integer(title, r"([0-9]+)[ -]Bedroom")
            if category == "whole_unit"
            else None
        )
        availability_text, available_from = self._availability(visible)
        lease_term = self._after(visible, "Preferred lease:", 3)
        summary = str(listing.get("description") or "")
        source_text = "\n".join(visible[:120])
        features = tuple(
            code
            for pattern, code in (
                (r"utilities included", "utilities_included"),
                (r"air(?:con| conditioning)", "air_conditioning"),
                (r"wi-?fi|internet", "internet_included"),
                (r"cooking allowed", "cooking_allowed"),
                (r"furnished", "furnished"),
            )
            if re.search(pattern, source_text + "\n" + description, re.IGNORECASE)
        )
        requirements = tuple(
            code
            for pattern, code in (
                (r"female only", "female_only"),
                (r"male only", "male_only"),
                (r"single pax only|single person only", "single_only"),
            )
            if re.search(pattern, source_text + "\n" + description, re.IGNORECASE)
        )
        images = tuple(
            ImageReference(url=url, position=index)
            for index, url in enumerate(dict.fromkeys(listing.get("image") or []))
            if self._is_approved_media(url)
        )
        locality = str(address_data.get("addressLocality") or "").strip()
        postal = str(address_data.get("postalCode") or "").strip()
        geo = listing.get("about", {}).get("geo", {})
        return ListingDetail(
            external_id=match.group("slug").rsplit("-", 1)[-1],
            source_url=detail_url,
            title=title,
            address=f"{address}, Singapore {postal}" if postal else address,
            asking_rent=Decimal(str(offers.get("price")))
            if offers.get("price") is not None
            else None,
            currency=str(offers.get("priceCurrency") or "SGD"),
            bedrooms=bedrooms,
            room_type=room_type,
            available_from=available_from,
            property_type=property_type,
            availability_text=availability_text,
            description=description or summary or None,
            source_details=ListingSourceDetails(
                category=category,
                tags=tuple(
                    value
                    for value in (property_type_label, room_type, locality, lease_term)
                    if value
                ),
                feature_codes=features,
                tenant_requirement_codes=requirements,
                labeled_fields={
                    key: value
                    for key, value in {
                        "postal_code": postal,
                        "address_locality": locality,
                        "preferred_lease": lease_term,
                        "source_latitude": str(geo.get("latitude") or ""),
                        "source_longitude": str(geo.get("longitude") or ""),
                        "description_contact_redacted": str(redacted).lower(),
                    }.items()
                    if value
                },
                property_type=property_type_label,
                availability_text=availability_text,
                fact_evidence={
                    key: {"source": source, "value": value}
                    for key, source, value in (
                        (
                            "asking_rent",
                            "schema.org/Offer",
                            str(offers.get("price") or ""),
                        ),
                        ("address", "schema.org/PostalAddress", address),
                        (
                            "available_from",
                            "visible listing facts",
                            str(available_from or availability_text or ""),
                        ),
                    )
                    if value
                },
                policy_evidence={
                    code: ({"source": "visible listing facts", "value": code},)
                    for code in (*features, *requirements)
                },
            ),
            images=images,
            contact=ContactData(),
            evidence={
                "source": "hozuko_public_sitemap_listing",
                "scope": "local_learning_only",
                "contacts": "not_collected",
            },
        )

    @staticmethod
    def _listing_json_ld(html: str) -> dict:
        for raw in re.findall(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            html,
            re.DOTALL | re.IGNORECASE,
        ):
            try:
                value = json.loads(html_module.unescape(raw))
            except json.JSONDecodeError:
                continue
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, dict) and item.get("@type") == "RealEstateListing":
                    return item
        raise AcquisitionError(
            "ADAPTER.REQUIRED_FIELD_MISSING", "listing JSON-LD is missing"
        )

    @staticmethod
    def _visible_lines(html: str) -> list[str]:
        parser = _VisibleText()
        parser.feed(html)
        return parser.parts

    @staticmethod
    def _between(lines: list[str], start: str, end: str) -> str:
        try:
            first = lines.index(start) + 1
            last = lines.index(end, first)
        except ValueError:
            return ""
        return "\n".join(lines[first:last]).strip()

    @staticmethod
    def _after(lines: list[str], marker: str, distance: int) -> str | None:
        try:
            index = lines.index(marker)
        except ValueError:
            return None
        ignored = {"Minimum lease information"}
        return next(
            (
                value
                for value in lines[index + 1 : index + distance + 1]
                if value not in ignored
            ),
            None,
        )

    @staticmethod
    def _availability(lines: list[str]) -> tuple[str | None, date | None]:
        value = next(
            (
                line
                for line in lines
                if re.fullmatch(
                    r"Available (?:immediately|from .+)", line, re.IGNORECASE
                )
            ),
            None,
        )
        if value is None:
            return None, None
        match = re.fullmatch(
            r"Available from ([0-9]{2} [A-Za-z]{3} [0-9]{4})", value, re.IGNORECASE
        )
        if match:
            try:
                parsed = (
                    datetime.strptime(match.group(1), "%d %b %Y")
                    .replace(tzinfo=UTC)
                    .date()
                )
                return value.lower(), parsed
            except ValueError:
                pass
        return value.lower(), None

    @classmethod
    def _redact_description(cls, value: str) -> tuple[str, bool]:
        kept: list[str] = []
        redacted = False
        for line in value.splitlines():
            if cls._contact_line.search(line) and (
                cls._phone.search(line) or "@" in line
            ):
                redacted = True
                continue
            line, prompt_count = cls._contact_prompt.subn("", line)
            redacted = redacted or prompt_count > 0
            cleaned, count = cls._phone.subn("[contact redacted]", line)
            redacted = redacted or count > 0
            kept.append(cleaned)
        return "\n".join(kept).strip(), redacted

    @staticmethod
    def _integer(value: str, pattern: str) -> int | None:
        match = re.search(pattern, value, re.IGNORECASE)
        return int(match.group(1)) if match else None

    def _is_approved_media(self, url: object) -> bool:
        if not isinstance(url, str):
            return False
        try:
            self.validate_url(url)
        except AcquisitionError:
            return False
        return True
