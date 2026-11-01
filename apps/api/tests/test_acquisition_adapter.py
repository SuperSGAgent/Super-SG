from datetime import date
from pathlib import Path

import pytest

from api.acquisition.adapters.shichengzufang import ShichengzufangAdapter
from api.acquisition.domain import (
    AcquisitionError,
    ExecutorMode,
    JobParameters,
    SourceSnapshot,
    material_diff,
)
from api.acquisition.property_type import PropertyTypeResolution

FIXTURES = Path(__file__).parent / "fixtures" / "acquisition"


def snapshot(**changes):
    values = {"adapter_version": "1.2.0", "parser_version": "shichengzufang-html-v6", "start_url": "https://www.shichengzufang.com/rentals", "executor_mode": ExecutorMode.HTTP}
    values.update(changes)
    return SourceSnapshot(**values)


def test_job_bounds_and_origin_are_frozen() -> None:
    ShichengzufangAdapter().validate_snapshot(snapshot())
    with pytest.raises(ValueError):
        JobParameters(item_limit=0, page_limit=1, request_interval_ms=250)
    with pytest.raises(ValueError):
        snapshot(start_url="https://evil.example/rentals")
    with pytest.raises(AcquisitionError, match="approved origin"):
        ShichengzufangAdapter().validate_url("https://www.shichengzufang.com.evil.example/house/1")


def test_discovery_is_stable_deduplicated_and_bounded_to_origin() -> None:
    page = ShichengzufangAdapter().discover((FIXTURES / "shichengzufang_discovery.html").read_text(), "https://www.shichengzufang.com/rentals")
    assert page.listing_urls == ("https://www.shichengzufang.com/house/SG-1001.html",)
    assert page.next_page_url == "https://www.shichengzufang.com/rentals?page=2"


def test_current_site_shape_skips_external_links_and_supports_numeric_listings() -> None:
    page = ShichengzufangAdapter().discover(
        '<h1 class="category-identity__title">单间租房</h1>' + (FIXTURES / "shichengzufang_live_shape.html").read_text().replace('/?page=2', '/c15?page=2'),
        "https://www.shichengzufang.com/c15",
    )
    assert page.listing_urls == ("https://www.shichengzufang.com/192066",)
    assert page.next_page_url == "https://www.shichengzufang.com/c15?page=2"


def test_pagination_rejects_a_regressive_active_next_link() -> None:
    page = ShichengzufangAdapter().discover(
        '<h1 class="category-identity__title">单间租房</h1><a class="listing-card" href="/123">Room</a><a class="page-item next" href="/c15?page=1">Next</a>',
        "https://www.shichengzufang.com/c15?page=2",
    )

    assert page.next_page_url is None
    assert page.pagination_anomaly is True


def test_pagination_treats_a_disabled_next_link_as_exhausted() -> None:
    page = ShichengzufangAdapter().discover(
        '<h1 class="category-identity__title">单间租房</h1><section class="listing-empty">没有符合条件的广告</section><a class="page-item next disabled" href="/c15?page=2">Next</a>',
        "https://www.shichengzufang.com/c15?page=2",
    )

    assert page.next_page_url is None
    assert page.pagination_anomaly is False


def test_current_detail_shape_extracts_location_contacts_and_gallery() -> None:
    detail = ShichengzufangAdapter().extract(
        (FIXTURES / "shichengzufang_live_detail_shape.html").read_text(),
        "https://www.shichengzufang.com/192066",
    )
    assert detail.external_id == "192066"
    assert detail.title == "Current room listing"
    assert detail.address == "Kovan, 高文"
    assert detail.asking_rent == 1600
    assert detail.description == "Bright room near transit. No smoking."
    assert detail.room_type == "单间租房"
    assert detail.source_details.tags == ("近地铁", "包水电", "可煮", "限女生", "带家具")
    assert detail.source_details.feature_codes == (
        "near_mrt",
        "utilities_included",
        "cooking_allowed",
        "furnished",
    )
    assert detail.source_details.tenant_requirement_codes == ("female_only",)
    assert detail.contact.phone is None
    assert detail.contact.whatsapp == "+6591234567"
    assert detail.contact.wechat == "room_owner"
    assert [image.url for image in detail.images] == [
        "https://www.shichengzufang.com/images/image/1/100.avif"
    ]


def test_detail_tags_are_scoped_to_current_listing_not_recommendations() -> None:
    detail = ShichengzufangAdapter().extract(
        (
            FIXTURES / "shichengzufang_detail_with_recommendations.html"
        ).read_text(),
        "https://www.shichengzufang.com/SAFE-1001",
    )

    assert detail.source_details.tags == ("包水电", "限女生")
    assert detail.source_details.feature_codes == ("utilities_included",)
    assert detail.source_details.tenant_requirement_codes == ("female_only",)
    assert detail.availability_text is None
    assert detail.furnishing is None
    assert "cooking_allowed" not in detail.source_details.policy_evidence
    assert "pets_allowed" not in detail.source_details.policy_evidence
    assert detail.source_details.evidence_conflicts == ()


def test_fact_evidence_identifies_title_description_and_source_tag() -> None:
    detail = ShichengzufangAdapter().extract(
        """
        <h1 class="node-view-title">HDB room for 2 pax</h1>
        <div class="node-details-card">
          <div><label>地址</label>10 Example Road</div>
          <div class="node-tag-row"><a class="node-tag">马上入住</a></div>
        </div>
        <div class="node-content-body">家具齐全，可煮</div>
        """,
        "https://www.shichengzufang.com/100200",
    )

    assert detail.source_details.fact_evidence["property_type"]["source"] == "listing_title"
    assert detail.source_details.fact_evidence["max_occupants"]["source"] == "listing_title"
    assert detail.source_details.fact_evidence["furnishing"]["source"] == "listing_description"
    availability = detail.source_details.fact_evidence["availability"]
    assert availability["source"] == "source_tag"
    assert availability["granularity"] == "immediate"
    assert availability["reference_basis"] == "parser_observed_at"
    assert detail.source_details.policy_evidence["cooking_allowed"][0]["source"] == "listing_description"


def test_conflicting_gender_evidence_requires_review_not_flexible_inference() -> None:
    features, requirements, evidence, conflicts = ShichengzufangAdapter()._classify_policies(
        (("source_tag", "限女生"), ("listing_description", "限男生"))
    )

    assert features == ()
    assert requirements == ("gender_conflict",)
    assert set(evidence) == {"female_only", "male_only"}
    assert conflicts[0]["resolution"] == "needs_review"


def test_detail_separates_contacts_and_preserves_evidence() -> None:
    detail = ShichengzufangAdapter().extract((FIXTURES / "shichengzufang_detail.html").read_text(), "https://www.shichengzufang.com/house/SG-1001.html")
    assert detail.external_id == "SG-1001"
    assert detail.asking_rent == 4200
    assert detail.bedrooms == 2
    assert detail.contact.phone == "+65 8123 4567"
    public = detail.model_dump(exclude={"contact", "images"})
    assert "+65 8123 4567" not in str(public)
    assert [image.position for image in detail.images] == [0, 1]


def test_detail_extracts_matching_facts_from_explicit_text() -> None:
    detail = ShichengzufangAdapter().extract(
        """
        <div class="node-view-title">HDB 普通房 2 pax 月底入住</div>
        <div>地址 10 Example Road</div>
        <div class="node-content-body">家具齐全，月底入住，最多2人</div>
        """,
        "https://www.shichengzufang.com/123456",
    )

    assert detail.availability_text.startswith("End of ")
    assert detail.max_occupants == 2
    assert detail.property_type == "hdb_block"
    assert detail.furnishing == "furnished"
    assert detail.source_details.max_occupants == 2


def test_availability_normalizes_common_chinese_timing_against_publication_date() -> None:
    adapter = ShichengzufangAdapter()

    ready = adapter._availability_fact("普通房，随时入住", date(2026, 9, 13))
    month_end = adapter._availability_fact("这个月底入住", date(2026, 9, 13))
    next_month = adapter._availability_fact("下月初入住", date(2026, 12, 20))
    explicit = adapter._availability_fact("9月25号后可以入住", date(2026, 9, 13))
    explicit_month_end = adapter._availability_fact(
        "10月底入住", date(2026, 9, 13)
    )

    assert (ready.text, ready.available_from) == ("Ready to move", date(2026, 9, 13))
    assert (month_end.text, month_end.available_from) == (
        "End of Sep 2026",
        date(2026, 9, 30),
    )
    assert (next_month.text, next_month.available_from) == (
        "Early Jan 2027",
        date(2027, 1, 1),
    )
    assert (explicit.text, explicit.available_from) == (
        "From 25 Sep 2026",
        date(2026, 9, 25),
    )
    assert (explicit_month_end.text, explicit_month_end.available_from) == (
        "End of Oct 2026",
        date(2026, 10, 31),
    )


def test_matching_facts_cover_real_listing_language() -> None:
    adapter = ShichengzufangAdapter()

    assert adapter._availability("随时可以入住") == "Ready to move"
    assert adapter._max_occupants("只能租1人") == 1
    assert adapter._max_occupants("可一人可两人") == 2
    assert adapter._max_occupants("两个人住 1200 一个月") == 2
    assert adapter._furnishing("提供双人床，衣柜，书桌和椅子") == "furnished"
    assert adapter._furnishing("明确说明不带家具") == "unfurnished"


def test_property_type_can_use_an_official_address_resolution() -> None:
    class Resolver:
        def resolve(self, text: str):
            assert "宏茂桥大牌574" in text
            return PropertyTypeResolution(
                property_type="hdb_block",
                source="data.gov.sg:hdb_property_information",
                matched_address="BLK 574 ANG MO KIO AVE 10",
                confidence=0.99,
            )

    detail = ShichengzufangAdapter(property_type_resolver=Resolver()).extract(
        """
        <div class="node-view-title">宏茂桥大牌574普通房</div>
        <div>地址 宏茂桥大牌574</div>
        <div class="node-content-body">安静房间，随时入住</div>
        """,
        "https://www.shichengzufang.com/574001",
    )

    assert detail.property_type == "hdb_block"
    assert detail.source_details.fact_evidence["property_type"] == {
        "source": "official_lookup",
        "provider": "data.gov.sg:hdb_property_information",
        "matched_address": "BLK 574 ANG MO KIO AVE 10",
        "confidence": 0.99,
        "value": "hdb_block",
    }


def test_required_selector_failure_is_honest() -> None:
    with pytest.raises(AcquisitionError) as error:
        ShichengzufangAdapter().extract("<html><body>changed</body></html>", "https://www.shichengzufang.com/house/SG-1001.html")
    assert error.value.code == "ADAPTER.REQUIRED_FIELD_MISSING"


def test_material_diff_ignores_technical_metadata() -> None:
    before = {"title": "Home", "asking_rent": "4000", "parser_trace": "a"}
    after = {"title": "Home", "asking_rent": "4200", "parser_trace": "b"}
    assert material_diff(before, after) == {"asking_rent": {"before": "4000", "after": "4200"}}
