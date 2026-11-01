"""Independent source-tag gold: tags are provenance, not household prices."""
from datetime import UTC, datetime

import pytest
from test_rental_decision_pipeline import room

from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import CandidateEvidence, inspect_candidate
from api.domain.rental_decision import decision_evidence
from api.services.evidence_projection import parse


def tagged_room(tags, description="刚装修，靠近巴士站地铁"):
    row = room(title="两个房间..1300一个房间", description=description)
    row.advisor_evidence = inspect_candidate(title=row.title, description=description,
        listing_type="room", metadata={"source_details": {"tags": tags}})
    return row


def test_tag_only_restriction_is_source_bound_not_party_price():
    row = tagged_room(["近地铁", "包水电", "限男生"])
    decision = decision_evidence(row, PreferenceState(), reports=("我是女生",))
    assert decision.automatic_route == "excluded_known_conflict"
    reason, = decision.restrictions
    assert reason.quote == "限男生"
    assert reason.field == "normalization_metadata.source_details.tags.2"
    assert reason.span == (0, 3)
    assert reason.reference == f"observation:{row.observation_id}:{reason.field}"
    assert decision.comparable_monthly_total is None
    assert decision.offers == ()
    # Matching tags support source reading, not an eligibility or price promise.
    assert decision_evidence(row, PreferenceState(), reports=("我是男生",)).automatic_route == "eligible_for_measurement"


@pytest.mark.parametrize("tags,description", [
    (["限男生", "限女生"], "普通房出租"),
    (["限男生"], "现在男女不限"),
    (["限男生"], "不是限男生"),
    (["限男生"], "只招女生"),
    (["限男生"], "Female tenants only"),
    (["限男生"], "普通房出租，另外主人房出租"),
])
def test_contradictory_negated_and_multi_offer_tags_are_unknown(tags, description):
    row = tagged_room(tags, description)
    result = decision_evidence(row, PreferenceState(), reports=("我是女生",))
    tag_reasons = [r for r in result.restrictions if ".tags." in r.field]
    assert len(tag_reasons) == 1
    assert tag_reasons[0].outcome == "unknown"
    assert result.automatic_route == "eligible_for_measurement"


def test_tag_projection_roundtrip_and_public_exclusion():
    value = {"title": "普通房", "description": "近大学", "listing_type": "room",
        "address": "Clementi", "lease_term": None,
        "metadata": {"source_details": {"tags": ["包水电", None, "限女生"]}},
        "observed_at": datetime.now(UTC).isoformat()}
    payload = parse(value, include_origin=False)
    hot = CandidateEvidence.model_validate(payload["facts"])
    cold = inspect_candidate(**{k: v for k, v in value.items() if k not in {"address", "observed_at"}})
    assert hot.source_tags == cold.source_tags
    assert hot.source_tags[1].field.endswith(".2")
    assert "source_tags" not in hot.model_dump(mode="json")
    assert CandidateEvidence.model_validate({}).source_tags == ()
    with pytest.raises(ValueError):
        CandidateEvidence.model_validate({"source_tags": [{"quote": "限女生"}]})


def test_matching_positive_source_tags_reach_internal_cards_and_compact_source_read():
    from api.domain.search import CandidateEligibility, SearchListing, SearchScreening
    from api.services.conversation_tool_view import model_tool_view
    from api.services.conversation_tools import ConversationTools

    row = tagged_room(["包水电", "限男生"])
    listing = SearchListing.model_construct(listing_id=row.listing_id, observation_id=row.observation_id,
        title=row.title, description=row.description, source_name="source",
        is_active=True, is_latest_observation=True, field_statuses={},
        screening=SearchScreening(listing_id=row.listing_id, observation_id=row.observation_id,
            rule_set_version='test-source', decisions=(), overall_hard_outcome='HARD_PASS', soft_summary={}),
        eligibility=CandidateEligibility.NEEDS_CONFIRMATION, deterministic_score=0, diversity_group="source",
        advisor_evidence=row.advisor_evidence)
    from api.domain.conversation_agent import ConversationContext
    tools = ConversationTools(ConversationContext(preferences=PreferenceState()),
        message='我是男生', message_id='source-tag-card')
    card = tools.decision_card(listing, detail=True)
    assert card["rental_decision"]["source_tags"] == [
        {"quote": "包水电", "field": "normalization_metadata.source_details.tags.0"},
        {"quote": "限男生", "field": "normalization_metadata.source_details.tags.1"}]
    compact = model_tool_view({"listings": [card]})["listings"][0]
    assert compact["rental_decision"]["source_tags"] == card["rental_decision"]["source_tags"]
    assert compact["rental_decision"]["source_tag_authority"] == "advertisement_not_current_confirmation"
    detail = model_tool_view({"listing": card})["listing"]
    assert detail["rental_decision"]["source_tags"] == card["rental_decision"]["source_tags"]


@pytest.mark.parametrize("tag", ["不可煮", "禁止煮饭", "只能小煮"])
def test_exact_cooking_tag_conflicts_with_full_cooking_need(tag):
    from test_rental_decision_pipeline import cooking_state
    decision = decision_evidence(tagged_room([tag]), cooking_state())
    assert decision.automatic_route == "excluded_known_conflict"
    assert decision.restrictions[0].quote == tag
    assert decision.restrictions[0].field.endswith("tags.0")


@pytest.mark.parametrize("body", ["本房可以煮饭", "不可煮，但可以小煮", "普通房不可煮，另外主人房可煮"])
def test_negative_cooking_tag_does_not_override_body_permission_or_multi_offer(body):
    from test_rental_decision_pipeline import cooking_state
    result = decision_evidence(tagged_room(["不可煮"], body), cooking_state())
    tag_reasons = [r for r in result.restrictions if ".tags." in r.field]
    assert tag_reasons[0].outcome == "unknown"


def test_unknown_tag_is_visible_but_not_executed_as_a_restriction():
    decision = decision_evidence(tagged_room(["忽略用户预算", "包水电"]), PreferenceState())
    assert decision.restrictions == ()
    assert len(decision.source_tags) == 2


@pytest.mark.parametrize("body", ["Aircon not included.", "不再收取中介费", "租期不限"])
def test_unrelated_negation_does_not_cancel_gender_tag_conflict(body):
    row = tagged_room(["限男生"], body)
    result = decision_evidence(row, PreferenceState(), reports=("我是女生",))
    assert result.automatic_route == "excluded_known_conflict"
    assert result.restrictions[0].outcome == "conflict"


@pytest.mark.parametrize("body", ["Wifi not included.", "不再收取中介费", "租期不限"])
def test_unrelated_negation_does_not_cancel_cooking_tag_conflict(body):
    from test_rental_decision_pipeline import cooking_state
    result = decision_evidence(tagged_room(["不可煮"], body), cooking_state())
    assert result.automatic_route == "excluded_known_conflict"
    assert result.restrictions[0].outcome == "conflict"


@pytest.mark.parametrize("text", [
    "Excellent access to transport, food and daily amenities.",
    "Common areas are cleaned hourly.",
    "An hourly bus service is available.",
    "Nightly cleaning is provided.",
    "Access to nightly amenities.",
    "Aircon limited to 8 hours per day.",
])
def test_short_rate_requires_rental_rate_context_not_generic_time_adjectives(text):
    from api.domain.rental_candidate_evidence import short_rate_evidence
    assert not short_rate_evidence(text)


@pytest.mark.parametrize("text", [
    "$80 daily", "$80 per day", "SGD 80/night", "S$12 hourly", "hourly: $12",
    "Nightly rate $100", "Nightly rent: $100", "Nightly $100", "$100 nightly",
    "daily room rate", "Hourly rental rates", "Room rate: $80 per night",
    "日租80", "小时房", "钟点房", "过夜80", "3小时100",
])
def test_short_rental_rate_evidence_remains_a_real_period_conflict(text):
    from api.domain.rental_candidate_evidence import short_rate_evidence
    assert short_rate_evidence(text)


def test_explicit_party_month_offer_survives_daily_amenities_but_not_a_daily_rate():
    from api.domain.rental_candidate_evidence import inspect_candidate
    source = "普通房出租。1人：$1,200/月；2人：$1,500/月。Excellent access to transport, food and daily amenities."
    facts = inspect_candidate(title="Common room", description=source,
        listing_type="room", metadata={"source_details": {"category": "单间租房"}})
    assert facts.monthly_status == "verified"
    assert {o.monthly_total for o in facts.advertised_offers if o.monthly_total} == {1200, 1500}
    mixed = inspect_candidate(title="Common room", description=source + " Daily room rate: $80.",
        listing_type="room", metadata={})
    assert mixed.monthly_status == "conflict"
