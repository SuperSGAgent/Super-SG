import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlparse
from zoneinfo import ZoneInfo

from api.acquisition.domain import (
    AcquisitionError,
    ContactData,
    DiscoveryPage,
    ImageReference,
    ListingDetail,
    ListingSourceDetails,
    SourceSnapshot,
)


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
        if tag == "img":
            values["_ancestor_classes"] = " ".join(
                item.get("class", "") for _, item, _ in self._stack
            )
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


class ShichengzufangAdapter:
    key = "shichengzufang"
    adapter_version = "1.1.0"
    parser_version = "shichengzufang-html-v3"
    allowed_domain = "www.shichengzufang.com"
    _listing_path = re.compile(
        r"/(?:((?:house|room|listing|zufang)/(?:detail/)?)([A-Za-z0-9_-]+)(?:\.html)?|([0-9]+))/?$"
    )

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
        found: list[str] = []
        next_candidates: list[str] = []
        disabled_next_seen = False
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
            if is_next:
                if "disabled" in label.split() or attrs.get("aria-disabled") == "true":
                    disabled_next_seen = True
                else:
                    next_candidates.append(candidate)
            if (
                self._listing_path.search(urlparse(candidate).path)
                and candidate not in found
            ):
                found.append(candidate)
        current_page = self._page_number(page_url)
        forward = sorted(
            {
                (self._page_number(candidate), candidate)
                for candidate in next_candidates
                if self._page_number(candidate) > current_page
            }
        )
        next_page = forward[0][1] if forward else None
        return DiscoveryPage(
            listing_urls=tuple(found),
            next_page_url=next_page,
            pagination_anomaly=bool(next_candidates and not forward and not disabled_next_seen),
        )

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
        phone = self._first(
            document, {}, ("contact-phone", "phone", "mobile"), (), required=False
        ) or self._whatsapp_phone(document)
        name = self._first(
            document,
            {},
            ("contact-name", "agent-name", "landlord-name"),
            (),
            required=False,
        )
        wechat = self._contact_attribute(document, "wechat")
        category = self._labeled(document, "分类")
        mrt = self._labeled(document, "地铁")
        tags = tuple(dict.fromkeys(document.texts("node-tag")))
        feature_codes, tenant_codes = self._classify_tags(tags, description)
        fact_text = " ".join((title, description or "", category or "", *tags))
        availability_text = self._availability(fact_text)
        max_occupants = self._max_occupants(fact_text)
        property_type = self._property_type(fact_text)
        furnishing = self._furnishing(fact_text)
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
            ),
            source_published_at=self._timestamp(
                document,
                structured,
                ("datePublished", "uploadDate"),
                ("published-at", "publish-time", "created"),
            ),
            source_updated_at=self._timestamp(
                document,
                structured,
                ("dateModified",),
                ("updated-at", "update-time", "modified"),
            ),
            images=images,
            contact=ContactData(name=name, phone=phone, whatsapp=phone, wechat=wechat),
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
    def _availability(text: str) -> str | None:
        compact = " ".join(text.split())
        markers = (
            ("Immediate", ("立即入住", "马上入住", "即可入住", "随时入住", "immediate move", "available now")),
            ("End of month", ("月底入住", "月末入住", "end of month")),
            ("Next month", ("下月入住", "下个月入住", "next month")),
        )
        lowered = compact.lower()
        for value, candidates in markers:
            if any(candidate.lower() in lowered for candidate in candidates):
                return value
        match = re.search(
            r"(?:可|可以|available\s*(?:from)?|入住(?:日期)?[:：]?)\s*"
            r"(\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{4}[/-]\d{1,2}[/-]\d{1,2})",
            compact,
            re.IGNORECASE,
        )
        return f"From {match.group(1)}" if match else None

    @staticmethod
    def _max_occupants(text: str) -> int | None:
        compact = " ".join(text.split()).lower()
        patterns = (
            r"(?:最多|限住|限|可住|适合)\s*(\d{1,2})\s*(?:人|位|pax)",
            r"(\d{1,2})\s*pax\b",
            r"(?:single|one)\s+(?:pax|person|tenant)\b",
        )
        for index, pattern in enumerate(patterns):
            match = re.search(pattern, compact, re.IGNORECASE)
            if match:
                return 1 if index == 2 else int(match.group(1))
        return None

    @staticmethod
    def _property_type(text: str) -> str | None:
        lowered = text.lower()
        markers = (
            ("hdb_block", ("hdb", "组屋", "政府组屋")),
            ("condominium", ("condo", "condominium", "公寓共管", "共管公寓")),
            ("landed", ("landed", "排屋", "联排", "别墅", "洋房", "terrace house", "semi-detached", "bungalow")),
            ("apartment", ("apartment", "私人公寓")),
        )
        for value, candidates in markers:
            if any(candidate in lowered for candidate in candidates):
                return value
        return None

    @staticmethod
    def _furnishing(text: str) -> str | None:
        lowered = text.lower()
        markers = (
            ("unfurnished", ("无家具", "不带家具", "unfurnished")),
            ("partially_furnished", ("部分家具", "partial furnished", "partially furnished")),
            ("furnished", ("带家具", "家具齐全", "全家具", "fully furnished", "furnished")),
        )
        for value, candidates in markers:
            if any(candidate in lowered for candidate in candidates):
                return value
        return None

    @staticmethod
    def _classify_tags(
        tags: tuple[str, ...], description: str | None
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        text = " ".join((*tags, description or ""))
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
        features = tuple(code for code, markers in feature_map.items() if any(marker in text for marker in markers))
        requirements = tuple(code for code, markers in requirement_map.items() if any(marker in text for marker in markers))
        has_female = any(marker in text for marker in ("限女生", "只限女生", "仅限女生"))
        has_male = any(marker in text for marker in ("限男生", "只限男生", "仅限男生"))
        if has_female and has_male:
            requirements = ("gender_flexible", *requirements)
        elif has_female:
            requirements = ("female_only", *requirements)
        elif has_male:
            requirements = ("male_only", *requirements)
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
    def _whatsapp_phone(document: _Document) -> str | None:
        for attrs, value in document.links:
            parsed = urlparse(attrs.get("href", ""))
            if parsed.hostname == "wa.me":
                return value.strip() or parsed.path.lstrip("/") or None
        return None

    @staticmethod
    def _contact_attribute(document: _Document, marker: str) -> str | None:
        for attrs, _ in document.text_by_attr:
            if marker in attrs.get("class", "").lower() and attrs.get(
                "data-clipboard-text"
            ):
                return attrs["data-clipboard-text"].strip() or None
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
