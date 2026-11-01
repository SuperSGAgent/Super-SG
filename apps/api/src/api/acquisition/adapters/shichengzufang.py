import json
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo

from api.acquisition.domain import (
    AcquisitionError,
    DiscoveryPage,
    ImageReference,
    ListingDetail,
    ListingSourceDetails,
    SourceSnapshot,
)
from api.acquisition.property_type import PropertyTypeResolver
from api.acquisition.shicheng_contacts import extract_contacts, redact_contacts


@dataclass(frozen=True)
class _AvailabilityFact:
    text: str | None = None
    available_from: date | None = None
    matched_text: str | None = None
    confidence: float = 0.0
    granularity: str | None = None
    earliest_date: date | None = None
    latest_date: date | None = None


class _Document(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[dict[str, str], str]] = []
        self.images: list[dict[str, str]] = []
        self.meta: list[dict[str, str]] = []
        self.scripts: list[tuple[dict[str, str], str]] = []
        self._stack: list[tuple[str, dict[str, str], list[str]]] = []
        self.text_by_attr: list[tuple[dict[str, str], str]] = []
        self.block_texts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        values["_ancestor_classes"] = " ".join(
            item.get("class", "") for _, item, _ in self._stack
        )
        values["_ancestor_ids"] = " ".join(
            item.get("id", "") for _, item, _ in self._stack
        )
        if tag == "img":
            self.images.append(values)
        elif tag == "meta":
            self.meta.append(values)
        self._stack.append((tag, values, []))

    def handle_data(self, data: str) -> None:
        for _, _, chunks in self._stack:
            chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        index = next(
            (
                i
                for i in range(len(self._stack) - 1, -1, -1)
                if self._stack[i][0] == tag
            ),
            None,
        )
        if index is None:
            return
        opened, attrs, chunks = self._stack.pop(index)
        value = " ".join("".join(chunks).split())
        if attrs:
            self.text_by_attr.append((attrs, value))
        if opened == "div" and value:
            self.block_texts.append(value)
        if opened == "a" and attrs.get("href"):
            if self._stack:
                attrs["_parent_class"] = self._stack[-1][1].get("class", "")
            self.links.append((attrs, value))
        elif opened == "script":
            self.scripts.append((attrs, "".join(chunks)))

    def texts(self, *markers: str) -> list[str]:
        wanted = set(markers)
        return [
            value
            for attrs, value in self.text_by_attr
            if value
            and any(
                marker in set(attrs.get("class", "").split())
                or attrs.get("id") == marker
                or attrs.get("data-field") == marker
                for marker in wanted
            )
        ]

    def has_marker(self, marker: str) -> bool:
        return any(
            marker in set(attrs.get("class", "").split())
            or attrs.get("id") == marker
            for attrs, _ in self.text_by_attr
        )

    def texts_within(self, marker: str, *targets: str) -> list[str]:
        wanted = set(targets)
        return [
            value
            for attrs, value in self.text_by_attr
            if value
            and any(
                target in set(attrs.get("class", "").split())
                or attrs.get("id") == target
                or attrs.get("data-field") == target
                for target in wanted
            )
            and (
                marker in set(attrs.get("_ancestor_classes", "").split())
                or marker in set(attrs.get("_ancestor_ids", "").split())
            )
        ]


class ShichengzufangAdapter:
    key = "shichengzufang"
    adapter_version = "1.2.0"
    parser_version = "shichengzufang-html-v6"
    allowed_domain = "www.shichengzufang.com"
    residential_catalog_labels = ("单间租房", "床位出租", "整套租房", "短期租房")
    # All four current canonical main catalogs expose 50 cards per full page.
    # A full page without navigation is not evidence of source exhaustion.
    catalog_page_size = 50
    _listing_path = re.compile(
        r"/(?:((?:house|room|listing|zufang)/(?:detail/)?)([A-Za-z0-9_-]+)(?:\.html)?|([0-9]+))/?$"
    )

    def __init__(
        self, *, property_type_resolver: PropertyTypeResolver | None = None
    ) -> None:
        self.property_type_resolver = property_type_resolver

    def validate_snapshot(self, snapshot: SourceSnapshot) -> None:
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

    def validate_url(self, url: str) -> str:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != self.allowed_domain
            or parsed.username
            or parsed.password
            or parsed.port
        ):
            raise AcquisitionError(
                "ADAPTER.URL_NOT_ALLOWED", "URL is outside the approved origin"
            )
        return url

    def discover(self, html: str, page_url: str) -> DiscoveryPage:
        self.validate_url(page_url)
        document = _Document()
        document.feed(html)
        location = urlparse(page_url)
        # The mixed parent has sales and, in current source HTML, its category
        # query links return false-empty results. Only the actual home catalog
        # links establish the residential frontier. Never widen manual filters.
        if location.path.rstrip("/") == "/c31":
            if location.query:
                raise AcquisitionError(
                    "ADAPTER.CATALOG_SCOPE_UNSUPPORTED",
                    "filtered mixed-parent entries cannot prove rental coverage",
                )
            home = next(
                (
                    self.validate_url(urljoin(page_url, attrs["href"]))
                    for attrs, label in document.links
                    if urlparse(urljoin(page_url, attrs["href"])).path == "/"
                    and label == "狮城租房网"
                ),
                None,
            )
            if home is None:
                raise AcquisitionError(
                    "ADAPTER.CATALOG_INVALID", "source catalog home link is missing"
                )
            return DiscoveryPage(
                listing_urls=(), catalog_urls=(home,),
                catalog_evidence={"source_home": home},
            )
        if location.path in {"", "/"}:
            if location.query:
                raise AcquisitionError(
                    "ADAPTER.CATALOG_SCOPE_UNSUPPORTED", "filtered home is unsupported"
                )
            required = self.residential_catalog_labels
            catalogs: dict[str, str] = {}
            for attrs, label in document.links:
                candidate = urljoin(page_url, attrs["href"])
                parsed = urlparse(candidate)
                if not re.fullmatch(r"/c\d+", parsed.path) or parsed.query:
                    continue
                for category in required:
                    if not re.fullmatch(rf"{category}(?:[\d,]+\s*条在线|欢迎发布)?", label):
                        continue
                    self.validate_url(candidate)
                    if category in catalogs and catalogs[category] != candidate:
                        raise AcquisitionError(
                            "ADAPTER.CATALOG_INVALID", "conflicting rental category links"
                        )
                    catalogs[category] = candidate
            if set(catalogs) != set(required) or len(set(catalogs.values())) != len(required):
                raise AcquisitionError(
                    "ADAPTER.CATALOG_INVALID", "residential rental category links are incomplete"
                )
            return DiscoveryPage(
                listing_urls=(), catalog_urls=tuple(catalogs[key] for key in required),
                catalog_evidence=catalogs, source_catalog_scope=True,
            )
        catalog_label = None
        if re.fullmatch(r"/c\d+/?", location.path):
            labels = set(document.texts("category-identity__title"))
            if len(labels) != 1 or not labels.issubset(self.residential_catalog_labels):
                raise AcquisitionError(
                    "ADAPTER.CATALOG_SCOPE_UNSUPPORTED", "category lacks a verified residential rental label"
                )
            catalog_label = next(iter(labels))
        found: list[str] = []
        next_candidates: list[str] = []
        forward_page_seen = False
        current_page = self._page_number(page_url)
        for attrs, _ in document.links:
            candidate = urljoin(page_url, attrs["href"])
            if urlparse(candidate).hostname != self.allowed_domain:
                continue
            candidate = self.validate_url(candidate)
            rel = attrs.get("rel", "").lower()
            label = f"{attrs.get('class', '')} {attrs.get('_parent_class', '')}".lower()
            is_next = (
                "next" in rel.split()
                or "next" in label.split()
                or attrs.get("aria-label", "").lower() == "next"
            )
            if is_next and "disabled" not in label.split() and attrs.get("aria-disabled") != "true":
                next_candidates.append(candidate)
            if (
                "pagination" in attrs.get("_ancestor_classes", "").split()
                and self._catalog_identity(candidate) == self._catalog_identity(page_url)
                and self._page_number(candidate) > current_page
            ):
                forward_page_seen = True
            if (
                self._listing_path.search(urlparse(candidate).path)
                and candidate not in found
                and (
                    "listing-card" in attrs.get("class", "").split()
                    or bool({"node-list", "node-card"} & set(attrs.get("_ancestor_classes", "").split()))
                )
            ):
                # Stable detail identity is in the path, never tracking queries.
                found.append(urlunparse(urlparse(candidate)._replace(query="", fragment="")))
        forward = sorted(
            {
                (self._page_number(candidate), candidate)
                for candidate in next_candidates
                if self._page_number(candidate) == current_page + 1
                and self._catalog_identity(candidate) == self._catalog_identity(page_url)
            }
        )
        next_page = forward[0][1] if forward else None
        if not found and not document.has_marker("listing-empty"):
            raise AcquisitionError(
                "ADAPTER.CATALOG_INVALID", "listing catalog or explicit empty state is missing"
            )
        if not found and (next_candidates or forward_page_seen):
            raise AcquisitionError(
                "ADAPTER.CATALOG_INVALID", "empty catalog contradicts active forward pagination"
            )
        disabled_terminal = any(
            {"next", "disabled"}.issubset(attrs.get("class", "").split())
            or ("next" in attrs.get("class", "").split() and attrs.get("aria-disabled") == "true")
            for attrs, _ in document.text_by_attr
        )
        if len(set(found)) >= self.catalog_page_size and not next_candidates and not disabled_terminal:
            raise AcquisitionError(
                "ADAPTER.CATALOG_INVALID", "full catalog page lost pagination or explicit terminal evidence"
            )
        return DiscoveryPage(
            listing_urls=tuple(dict.fromkeys(found)),
            next_page_url=next_page,
            pagination_anomaly=bool(
                (next_candidates and (len(forward) != 1 or len(set(next_candidates)) != 1))
                or (forward_page_seen and not next_candidates)
            ),
            catalog_label=catalog_label,
        )

    @staticmethod
    def _catalog_identity(url: str) -> tuple[str, tuple[tuple[str, tuple[str, ...]], ...]]:
        parsed = urlparse(url)
        query = parse_qs(parsed.query, keep_blank_values=True)
        query.pop("page", None)
        return parsed.path, tuple(sorted((key, tuple(values)) for key, values in query.items()))

    @staticmethod
    def _page_number(url: str) -> int:
        raw = (parse_qs(urlparse(url).query).get("page") or ["1"])[0]
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            return 1

    def extract(self, html: str, detail_url: str) -> ListingDetail:
        self.validate_url(detail_url)
        document = _Document()
        document.feed(html)
        structured = self._json_ld(document)
        external_id = self._external_id(detail_url, document, structured)
        title = self._first(
            document,
            structured,
            ("listing-title", "title", "house-title", "node-view-title"),
            ("name", "headline"),
        )
        address = self._first(
            document,
            structured,
            ("listing-address", "address", "house-address"),
            ("address",),
            required=False,
        ) or self._labeled(document, "地址", "地铁")
        if not external_id or not title or not address:
            raise AcquisitionError(
                "ADAPTER.REQUIRED_FIELD_MISSING", "required identity selector missing"
            )
        description = self._first(
            document,
            structured,
            ("listing-description", "description", "house-description", "node-content-body"),
            ("description",),
            required=False,
        )
        price_text = self._first(
            document,
            structured,
            ("listing-price", "price", "rent", "price-value"),
            ("price",),
            required=False,
        )
        bedrooms_text = self._first(
            document,
            structured,
            ("bedrooms", "bedroom"),
            ("numberOfRooms",),
            required=False,
        )
        images = self._images(document, structured, detail_url)
        contact = extract_contacts(
            document.text_by_attr,
            has_details_card=document.has_marker("node-details-card"),
        )
        title = redact_contacts(title, contact)
        address = redact_contacts(address, contact)
        description = redact_contacts(description, contact)
        category = redact_contacts(self._labeled(document, "分类"), contact)
        mrt = redact_contacts(self._labeled(document, "地铁"), contact)
        tags = tuple(redact_contacts(tag, contact) for tag in self._listing_tags(document))
        source_published_at = self._timestamp(
            document,
            structured,
            ("datePublished", "uploadDate"),
            ("published-at", "publish-time", "created"),
        )
        fact_segments = (
            ("listing_title", title),
            ("listing_description", description or ""),
            ("listing_address", address),
            ("source_category", category or ""),
            *(("source_tag", tag) for tag in tags),
        )
        fact_text = " ".join(value for _, value in fact_segments if value)
        (
            feature_codes,
            tenant_codes,
            policy_evidence,
            evidence_conflicts,
        ) = self._classify_policies(fact_segments)
        reference_date = (
            source_published_at.astimezone(ZoneInfo("Asia/Singapore")).date()
            if source_published_at is not None
            else datetime.now(ZoneInfo("Asia/Singapore")).date()
        )
        availability = self._availability_fact(fact_text, reference_date)
        availability_text = availability.text
        max_occupants, max_occupants_match = self._max_occupants_fact(fact_text)
        property_type, property_type_match = self._property_type_fact(fact_text)
        furnishing, furnishing_match = self._furnishing_fact(fact_text)
        fact_evidence: dict[str, dict[str, object]] = {}
        if availability.text:
            source = self._evidence_source(availability.matched_text, fact_segments)
            fact_evidence["availability"] = {
                "source": source,
                "matched_text": availability.matched_text,
                "confidence": self._source_confidence(
                    source, availability.confidence
                ),
                "value": availability.text,
                "available_from": (
                    availability.available_from.isoformat()
                    if availability.available_from
                    else None
                ),
                "granularity": availability.granularity,
                "earliest_date": (
                    availability.earliest_date.isoformat()
                    if availability.earliest_date
                    else None
                ),
                "latest_date": (
                    availability.latest_date.isoformat()
                    if availability.latest_date
                    else None
                ),
                "reference_date": reference_date.isoformat(),
                "reference_basis": (
                    "source_published_at"
                    if source_published_at is not None
                    else "parser_observed_at"
                ),
                "interpretation": "availability_window; available_from is a compatibility anchor",
            }
        if property_type:
            source = self._evidence_source(property_type_match, fact_segments)
            fact_evidence["property_type"] = {
                "source": source,
                "matched_text": property_type_match,
                "confidence": self._source_confidence(source, 0.96),
                "value": property_type,
            }
        elif self.property_type_resolver is not None:
            resolution = self.property_type_resolver.resolve(fact_text)
            if resolution is not None:
                property_type = resolution.property_type
                fact_evidence["property_type"] = {
                    "source": "official_lookup",
                    "provider": resolution.source,
                    "matched_address": resolution.matched_address,
                    "confidence": resolution.confidence,
                    "value": resolution.property_type,
                }
        if furnishing:
            source = self._evidence_source(furnishing_match, fact_segments)
            fact_evidence["furnishing"] = {
                "source": source,
                "matched_text": furnishing_match,
                "confidence": self._source_confidence(source, 0.98),
                "value": furnishing,
            }
        if max_occupants is not None:
            source = self._evidence_source(max_occupants_match, fact_segments)
            fact_evidence["max_occupants"] = {
                "source": source,
                "matched_text": max_occupants_match,
                "confidence": self._source_confidence(source, 0.96),
                "value": max_occupants,
            }
        labeled_fields = {
            label: value
            for label in ("日期", "分类", "地铁", "价格")
            if (value := self._labeled(document, label))
        }
        return ListingDetail(
            external_id=external_id,
            source_url=detail_url,
            title=title,
            address=address,
            asking_rent=self._number(price_text),
            bedrooms=int(self._number(bedrooms_text))
            if self._number(bedrooms_text) is not None
            else None,
            description=description,
            room_type=category,
            available_from=availability.available_from,
            property_type=property_type,
            availability_text=availability_text,
            max_occupants=max_occupants,
            furnishing=furnishing,
            source_details=ListingSourceDetails(
                category=category,
                mrt=mrt,
                tags=tags,
                feature_codes=feature_codes,
                tenant_requirement_codes=tenant_codes,
                labeled_fields=labeled_fields,
                property_type=property_type,
                availability_text=availability_text,
                max_occupants=max_occupants,
                furnishing=furnishing,
                fact_evidence=fact_evidence,
                policy_evidence=policy_evidence,
                evidence_conflicts=evidence_conflicts,
            ),
            source_published_at=source_published_at,
            source_updated_at=self._timestamp(
                document,
                structured,
                ("dateModified",),
                ("updated-at", "update-time", "modified"),
            ),
            images=images,
            contact=contact,
            evidence={
                "title": title,
                "address": address,
                **({"asking_rent": price_text} if price_text else {}),
                **({"category": category} if category else {}),
                **({"tags": " | ".join(tags)} if tags else {}),
                **({"availability": availability_text} if availability_text else {}),
                **({"max_occupants": str(max_occupants)} if max_occupants else {}),
                **({"property_type": property_type} if property_type else {}),
                **({"furnishing": furnishing} if furnishing else {}),
            },
        )

    @staticmethod
    def _listing_tags(document: _Document) -> tuple[str, ...]:
        if document.has_marker("node-details-card"):
            values = document.texts_within("node-details-card", "node-tag")
        else:
            values = [
                value
                for attrs, value in document.text_by_attr
                if value
                and "node-tag" in set(attrs.get("class", "").split())
                and "node-tag-row"
                in set(attrs.get("_ancestor_classes", "").split())
                and "node-card-tags"
                not in set(attrs.get("_ancestor_classes", "").split())
            ]
        return tuple(dict.fromkeys(values))

    @staticmethod
    def _evidence_source(
        matched_text: str | None, segments: tuple[tuple[str, str], ...]
    ) -> str:
        if not matched_text:
            return "derived_unknown"
        needle = matched_text.casefold().strip()
        for source, value in segments:
            if needle and needle in value.casefold():
                return source
        return "derived_unknown"

    @staticmethod
    def _source_confidence(source: str, confidence: float) -> float:
        ceilings = {
            "source_tag": 0.99,
            "listing_title": 0.98,
            "listing_description": 0.97,
            "source_category": 0.95,
            "listing_address": 0.9,
            "derived_unknown": 0.7,
        }
        return min(confidence, ceilings.get(source, 0.9))

    @staticmethod
    def _availability_fact(text: str, reference_date: date) -> _AvailabilityFact:
        compact = " ".join(text.split())
        signal = re.search(
            r"随时(?:可以|可)?入住|立即(?:可以|可)?入住|马上(?:可以|可)?入住|"
            r"即刻(?:可以|可)?入住|即日起(?:可以|可)?入住|即可入住|拎包入住|"
            r"下个月月底入住|下月底入住|下个月月初入住|下月初入住|"
            r"(?:(?:\d{4})年)?\s*\d{1,2}\s*月\s*(?:底|末|\d{1,2}[日号](?:后|起)?)?\s*(?:可以|可)?\s*入住|"
            r"(?:available\s+(?:from\s+)?(?:immediately|now)|move\s+in\s+immediately|"
            r"ready\s+to\s+move|end\s+of\s+(?:next\s+)?month|next\s+month)",
            compact,
            re.IGNORECASE,
        )
        if signal is not None:
            compact = signal.group(0)
        lowered = compact.lower()
        immediate_patterns = (
            r"随时(?:可以|可)?入住",
            r"立即(?:可以|可)?入住",
            r"马上(?:可以|可)?入住",
            r"即刻(?:可以|可)?入住",
            r"即日起(?:可以|可)?入住",
            r"即可入住",
            r"拎包入住",
            r"ready\s+to\s+move",
            r"move\s+in\s+immediately",
            r"available\s+(?:immediately|now)",
        )
        for pattern in immediate_patterns:
            match = re.search(pattern, lowered)
            if match and not re.search(
                rf"(?:不|非|不能|不可|not\s+)\s*{pattern}", lowered
            ):
                return _AvailabilityFact(
                    text="Ready to move",
                    available_from=reference_date,
                    matched_text=match.group(0),
                    confidence=0.99,
                    granularity="immediate",
                    earliest_date=reference_date,
                )
        if marker := next(
            (
                value
                for value in ("下月底入住", "下个月月底入住", "end of next month")
                if value in lowered
            ),
            None,
        ):
            month = 1 if reference_date.month == 12 else reference_date.month + 1
            year = reference_date.year + (reference_date.month == 12)
            target = date(year, month, monthrange(year, month)[1])
            return _AvailabilityFact(
                text=target.strftime("End of %b %Y"),
                available_from=target,
                matched_text=marker,
                confidence=0.98,
                granularity="end_of_month",
                earliest_date=target - timedelta(days=6),
                latest_date=target,
            )
        explicit_month_end = re.search(
            r"(?:(\d{4})年)?\s*(\d{1,2})\s*月\s*(?:底|末)\s*(?:可以|可)?\s*入住",
            compact,
        )
        if explicit_month_end:
            year = int(explicit_month_end.group(1) or reference_date.year)
            month = int(explicit_month_end.group(2))
            if explicit_month_end.group(1) is None and month < reference_date.month:
                year += 1
            try:
                target = date(year, month, monthrange(year, month)[1])
            except ValueError:
                target = None
            if target:
                return _AvailabilityFact(
                    text=target.strftime("End of %b %Y"),
                    available_from=target,
                    matched_text=explicit_month_end.group(0),
                    confidence=0.99,
                    granularity="end_of_month",
                    earliest_date=target - timedelta(days=6),
                    latest_date=target,
                )
        if marker := next(
            (
                value
                for value in ("本月底入住", "这个月底入住", "月底入住", "月末入住", "end of month")
                if value in lowered
            ),
            None,
        ):
            target = date(
                reference_date.year,
                reference_date.month,
                monthrange(reference_date.year, reference_date.month)[1],
            )
            return _AvailabilityFact(
                text=target.strftime("End of %b %Y"),
                available_from=target,
                matched_text=marker,
                confidence=0.98,
                granularity="end_of_month",
                earliest_date=target - timedelta(days=6),
                latest_date=target,
            )
        if marker := next(
            (
                value
                for value in ("下月初入住", "下个月月初入住", "early next month")
                if value in lowered
            ),
            None,
        ):
            month = 1 if reference_date.month == 12 else reference_date.month + 1
            year = reference_date.year + (reference_date.month == 12)
            target = date(year, month, 1)
            return _AvailabilityFact(
                text=target.strftime("Early %b %Y"),
                available_from=target,
                matched_text=marker,
                confidence=0.94,
                granularity="early_month",
                earliest_date=target,
                latest_date=target + timedelta(days=9),
            )
        if marker := next(
            (
                value
                for value in ("下月入住", "下个月入住", "next month")
                if value in lowered
            ),
            None,
        ):
            month = 1 if reference_date.month == 12 else reference_date.month + 1
            year = reference_date.year + (reference_date.month == 12)
            target = date(year, month, 1)
            return _AvailabilityFact(
                text=target.strftime("%b %Y"),
                available_from=target,
                matched_text=marker,
                confidence=0.92,
                granularity="month",
                earliest_date=target,
                latest_date=date(target.year, target.month, monthrange(target.year, target.month)[1]),
            )
        chinese_date = re.search(
            r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号](?:后|起)?(?:可|可以)?入住?",
            compact,
        )
        if chinese_date:
            year = int(chinese_date.group(1) or reference_date.year)
            month = int(chinese_date.group(2))
            day = int(chinese_date.group(3))
            if chinese_date.group(1) is None and (month, day) < (
                reference_date.month,
                reference_date.day,
            ):
                year += 1
            try:
                target = date(year, month, day)
            except ValueError:
                target = None
            if target:
                return _AvailabilityFact(
                    text=target.strftime("From %d %b %Y"),
                    available_from=target,
                    matched_text=chinese_date.group(0),
                    confidence=0.99,
                    granularity="day",
                    earliest_date=target,
                    latest_date=target,
                )
        chinese_month = re.search(
            r"(?:(\d{4})年)?\s*(\d{1,2})\s*月\s*(?:可以|可)?\s*入住",
            compact,
        )
        if chinese_month:
            year = int(chinese_month.group(1) or reference_date.year)
            month = int(chinese_month.group(2))
            if chinese_month.group(1) is None and month < reference_date.month:
                year += 1
            try:
                target = date(year, month, 1)
            except ValueError:
                target = None
            if target:
                return _AvailabilityFact(
                    text=target.strftime("%b %Y"),
                    available_from=target,
                    matched_text=chinese_month.group(0),
                    confidence=0.9,
                    granularity="month",
                    earliest_date=target,
                    latest_date=date(target.year, target.month, monthrange(target.year, target.month)[1]),
                )
        match = re.search(
            r"(?:可|可以|available\s*(?:from)?|入住(?:日期)?[:：]?)\s*"
            r"(\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{4}[/-]\d{1,2}[/-]\d{1,2})",
            compact,
            re.IGNORECASE,
        )
        return (
            _AvailabilityFact(
                text=f"From {match.group(1)}",
                matched_text=match.group(0),
                confidence=0.9,
                granularity="raw_date",
            )
            if match
            else _AvailabilityFact()
        )

    @classmethod
    def _availability(cls, text: str) -> str | None:
        return cls._availability_fact(
            text, datetime.now(ZoneInfo("Asia/Singapore")).date()
        ).text

    @staticmethod
    def _max_occupants_fact(text: str) -> tuple[int | None, str | None]:
        compact = " ".join(text.split()).lower()
        for chinese, arabic in {
            "一个人": "1人",
            "一人": "1人",
            "两个人": "2人",
            "两人": "2人",
            "二人": "2人",
            "三个人": "3人",
            "三人": "3人",
            "四个人": "4人",
            "四人": "4人",
            "五个人": "5人",
            "五人": "5人",
            "六个人": "6人",
            "六人": "6人",
        }.items():
            compact = compact.replace(chinese, arabic)
        patterns = (
            r"(?:最多|限住|限|可住|适合)\s*(\d{1,2})\s*(?:人|位|pax)",
            r"(?:只能|只可|仅限|只限)\s*(?:租|住)?\s*(\d{1,2})\s*(?:人|位|pax)",
            r"(\d{1,2})\s*pax\b",
            r"(\d{1,2})\s*人(?:间|一间)",
            r"(\d{1,2})\s*人\s*(?:住|入住|居住)",
        )
        candidates = [
            (int(match.group(1)), match.group(0))
            for pattern in patterns
            for match in re.finditer(pattern, compact, re.IGNORECASE)
            if 1 <= int(match.group(1)) <= 20
        ]
        if re.search(
            r"(?:(?:仅限|只限|只招)\s*(?:单人|一人)|严禁合住)|(?:single|one)\s+(?:pax|person|tenant)\b",
            compact,
            re.IGNORECASE,
        ):
            candidates.append((1, "single occupant restriction"))
        flexible = re.search(
            r"可\s*1\s*人\s*可\s*2\s*人|1\s*(?:或|/|-)\s*2\s*(?:人|pax)",
            compact,
        )
        if flexible:
            candidates.append((2, flexible.group(0)))
        if candidates:
            return max(candidates, key=lambda item: item[0])
        return None, None

    @classmethod
    def _max_occupants(cls, text: str) -> int | None:
        return cls._max_occupants_fact(text)[0]

    @staticmethod
    def _property_type_fact(text: str) -> tuple[str | None, str | None]:
        lowered = text.lower()
        markers = (
            ("hdb_block", ("hdb", "组屋", "政府组屋")),
            ("condominium", ("condo", "condominium", "公寓共管", "共管公寓")),
            ("landed", ("landed", "排屋", "联排", "别墅", "洋房", "terrace house", "semi-detached", "bungalow")),
            ("apartment", ("apartment", "私人公寓")),
        )
        for value, candidates in markers:
            if match := next(
                (candidate for candidate in candidates if candidate in lowered), None
            ):
                return value, match
        if "公寓" in lowered and not any(
            marker in lowered for marker in ("酒店公寓", "学生公寓", "服务式公寓")
        ):
            return "condominium", "公寓"
        return None, None

    @classmethod
    def _property_type(cls, text: str) -> str | None:
        return cls._property_type_fact(text)[0]

    @staticmethod
    def _furnishing_fact(text: str) -> tuple[str | None, str | None]:
        lowered = text.lower()
        markers = (
            ("unfurnished", ("无家具", "不带家具", "空房出租", "unfurnished")),
            ("partially_furnished", ("部分家具", "基本家具", "partial furnished", "partially furnished")),
            (
                "furnished",
                (
                    "带家具",
                    "家具齐全",
                    "家具家电齐全",
                    "家私齐全",
                    "全套家具",
                    "全家具",
                    "拎包入住",
                    "fully furnished",
                    "well furnished",
                    "furnished well",
                    "furnished",
                ),
            ),
        )
        for value, candidates in markers:
            if match := next(
                (candidate for candidate in candidates if candidate in lowered), None
            ):
                return value, match
        furniture_groups = (
            ("bed", ("双人床", "单人床", "双层床", "床垫", " bed ")),
            ("wardrobe", ("衣柜", "衣橱", "wardrobe")),
            ("desk", ("书桌", "写字台", "desk")),
            ("chair", ("椅子", "chair")),
            ("appliance", ("洗衣机", "冰箱", "电视", "washer", "refrigerator")),
        )
        detected = {
            label
            for label, candidates in furniture_groups
            if any(candidate in f" {lowered} " for candidate in candidates)
        }
        if "bed" in detected and len(detected) >= 2:
            return "furnished", ", ".join(sorted(detected))
        return None, None

    @classmethod
    def _furnishing(cls, text: str) -> str | None:
        return cls._furnishing_fact(text)[0]

    @classmethod
    def _classify_policies(
        cls, segments: tuple[tuple[str, str], ...]
    ) -> tuple[
        tuple[str, ...],
        tuple[str, ...],
        dict[str, list[dict[str, object]]],
        tuple[dict[str, object], ...],
    ]:
        feature_map = {
            "near_mrt": ("近地铁", "靠近地铁", "地铁站"),
            "utilities_included": ("包水电", "水电全包", "水电网全包"),
            "internet_included": ("包网", "网络全包", "水电网"),
            "cooking_allowed": ("可煮", "可以煮", "允许煮"),
            "no_agent_fee": ("无中介费", "免中介费"),
            "immediate_move_in": ("马上入住", "即可入住", "随时入住"),
            "air_conditioning": ("空调房", "有空调"),
            "furnished": ("带家具", "家具齐全"),
            "private_bathroom": ("独立卫生间", "独卫"),
            "address_registration": ("可报地址", "可注册地址"),
            "short_term_allowed": ("可短租", "接受短租"),
            "pets_allowed": ("可养宠物", "允许宠物"),
        }
        requirement_map = {
            "no_night_shift": ("不要夜班", "不接受夜班", "非夜班"),
            "no_smoking": ("不可抽烟", "禁止吸烟", "不抽烟"),
            "no_pets": ("不可养宠物", "禁止宠物", "无宠物"),
            "couples_allowed": ("可情侣", "欢迎情侣", "情侣可"),
            "students_allowed": ("学生可", "欢迎学生"),
            "professionals_only": ("专业人士", "工作人士"),
        }
        policy_evidence: dict[str, list[dict[str, object]]] = {}

        def matches(
            code: str, markers: tuple[str, ...]
        ) -> list[dict[str, object]]:
            found: list[dict[str, object]] = []
            for source, text in segments:
                for marker in markers:
                    if marker in text:
                        found.append(
                            {
                                "source": source,
                                "matched_text": marker,
                                "confidence": cls._source_confidence(source, 0.98),
                            }
                        )
                        break
            if found:
                policy_evidence[code] = found
            return found

        features = tuple(
            code for code, markers in feature_map.items() if matches(code, markers)
        )
        requirements = tuple(
            code
            for code, markers in requirement_map.items()
            if matches(code, markers)
        )
        female = matches("female_only", ("限女生", "只限女生", "仅限女生"))
        male = matches("male_only", ("限男生", "只限男生", "仅限男生"))
        flexible = matches(
            "gender_flexible", ("男女不限", "性别不限", "不限男女", "male or female")
        )
        conflicts: list[dict[str, object]] = []
        has_female = bool(female)
        has_male = bool(male)
        if has_female and has_male:
            requirements = ("gender_conflict", *requirements)
            conflicts.append(
                {
                    "field": "tenant_gender",
                    "values": ["female_only", "male_only"],
                    "evidence": [*female, *male],
                    "resolution": "needs_review",
                }
            )
        elif has_female:
            requirements = ("female_only", *requirements)
        elif has_male:
            requirements = ("male_only", *requirements)
        elif flexible:
            requirements = ("gender_flexible", *requirements)
        return features, requirements, policy_evidence, tuple(conflicts)

    @classmethod
    def _classify_tags(
        cls, tags: tuple[str, ...], description: str | None
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        features, requirements, _, _ = cls._classify_policies(
            (
                ("listing_description", description or ""),
                *(("source_tag", tag) for tag in tags),
            )
        )
        return features, requirements

    @staticmethod
    def _json_ld(document: _Document) -> dict[str, object]:
        for attrs, body in document.scripts:
            if attrs.get("type", "").lower() == "application/ld+json":
                try:
                    value = json.loads(body)
                    if isinstance(value, list):
                        value = next(
                            (item for item in value if isinstance(item, dict)), {}
                        )
                    if isinstance(value, dict):
                        return value
                except json.JSONDecodeError:
                    continue
        return {}

    def _external_id(
        self, url: str, document: _Document, structured: dict[str, object]
    ) -> str | None:
        value = structured.get("sku") or structured.get("productID")
        if value:
            return str(value).strip()
        for meta in document.meta:
            if meta.get("name") in {"listing-id", "external-id"} and meta.get(
                "content"
            ):
                return meta["content"].strip()
        match = self._listing_path.search(urlparse(url).path)
        if match:
            return match.group(2) or match.group(3)
        query = parse_qs(urlparse(url).query)
        return (query.get("id") or [None])[0]

    @staticmethod
    def _first(
        document: _Document,
        structured: dict[str, object],
        markers: tuple[str, ...],
        keys: tuple[str, ...],
        *,
        required: bool = True,
    ) -> str | None:
        texts = document.texts(*markers)
        if texts:
            return texts[0]
        for key in keys:
            value = structured.get(key)
            if isinstance(value, dict):
                value = value.get("streetAddress")
            if value is not None and str(value).strip():
                return str(value).strip()
        return None

    def _images(
        self, document: _Document, structured: dict[str, object], page_url: str
    ) -> tuple[ImageReference, ...]:
        candidates: list[str] = []
        value = structured.get("image")
        if isinstance(value, str):
            candidates.append(value)
        elif isinstance(value, list):
            candidates.extend(str(item) for item in value)
        gallery = [
            image
            for image in document.images
            if "node-lightgallery" in image.get("_ancestor_classes", "")
            or urlparse(
                urljoin(
                    page_url,
                    image.get("data-src") or image.get("src", ""),
                )
            ).path.startswith("/images/")
        ]
        candidates.extend(
            image.get("data-src") or image.get("src", "")
            for image in gallery
            if image.get("data-src") or image.get("src")
        )
        result: list[ImageReference] = []
        for candidate in candidates:
            url = urljoin(page_url, candidate)
            self.validate_url(url)
            if url not in {item.url for item in result}:
                result.append(ImageReference(url=url, position=len(result)))
        return tuple(result)

    @staticmethod
    def _labeled(document: _Document, *labels: str) -> str | None:
        for value in document.block_texts:
            for label in labels:
                if value.startswith(label):
                    result = value[len(label):].strip()
                    if result:
                        return result
        return None

    @staticmethod
    def _number(value: str | None):
        if value is None:
            return None
        match = re.search(r"\d[\d,]*(?:\.\d+)?", value)
        return None if match is None else match.group(0).replace(",", "")

    @staticmethod
    def _timestamp(
        document: _Document,
        structured: dict[str, object],
        keys: tuple[str, ...],
        markers: tuple[str, ...],
    ) -> datetime | None:
        candidates = [structured.get(key) for key in keys]
        candidates.extend(document.texts(*markers))
        candidates.append(ShichengzufangAdapter._labeled(document, "日期"))
        for candidate in candidates:
            if candidate is None:
                continue
            value = str(candidate).strip()
            relative = re.search(r"(\d+)\s*(分钟前|小时前|天前)", value)
            if relative is not None:
                amount = int(relative.group(1))
                unit = relative.group(2)
                delta = {
                    "分钟前": timedelta(minutes=amount),
                    "小时前": timedelta(hours=amount),
                    "天前": timedelta(days=amount),
                }[unit]
                return (datetime.now(ZoneInfo("Asia/Singapore")) - delta).astimezone(
                    UTC
                )
            match = re.search(
                r"\d{4}-\d{1,2}-\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?",
                value,
            )
            if match is None:
                continue
            cleaned = match.group(0).replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(cleaned)
            except ValueError:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Singapore"))
            return parsed.astimezone(UTC)
        return None
