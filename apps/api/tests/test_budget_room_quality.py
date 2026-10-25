from decimal import Decimal
from types import SimpleNamespace

import pytest
from test_advisor_ranking import inventory
from test_progressive_recommendations import _listing

from api.domain.advisor_ranking import rank_search_result
from api.domain.listing_scope import SourceScope
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.domain.room_quality import room_quality, value_key
from api.domain.search import CandidateEligibility
from api.services.candidate_pool import comparison_ids
from api.services.conversation_tool_view import model_tool_view
from api.services.conversation_tools import ConversationTools


def room(rent, description="", **changes):
    return _listing(eligibility=CandidateEligibility.ELIGIBLE, rent=rent).model_copy(update={
        "description": description, "rental_mode": "shared",
        "advisor_evidence": CandidateEvidence(monthly_status="verified", privacy="private_room",
            source_scope=SourceScope(value="room")), **changes})


def ordered(*rooms, state=None):
    return rank_search_result(state or PreferenceState(), inventory(*rooms)).listings


def test_comfort_upgrade_beats_cheap_baseline_but_higher_price_alone_does_not():
    cheap = room(900, "无窗，共用卫生间")
    better = room(1450, "有窗，独立卫生间")
    expensive_twin = room(1490, "有窗，独立卫生间")
    assert ordered(cheap, expensive_twin, better)[0].listing_id == better.listing_id
    assert value_key(better) < value_key(expensive_twin)
    assert room_quality(cheap).features


@pytest.mark.parametrize("quote", ["价格优先", "能省则省", "Keep costs down"])
def test_explicit_economy_wins_without_changing_hard_ceiling_or_needs(quote):
    state = PreferenceState(values=(PreferenceValue(field="priority", value="price",
        strength="soft", source_message_id="u", evidence_text=quote),))
    cheap, upgrade = room(900), room(1450, "有窗，独卫")
    before = state.model_dump(mode="json")
    assert ordered(upgrade, cheap, state=state)[0].listing_id == cheap.listing_id
    assert state.model_dump(mode="json") == before


def test_unknown_period_cannot_qualify_upgrade_and_whole_unit_size_is_not_room_size():
    unknown = room(1450, "有窗，独卫", advisor_evidence=CandidateEvidence(privacy="private_room"))
    known = room(1000, "有窗")
    assert ordered(unknown, known)[0].listing_id == known.listing_id
    assert not any(f.feature == "room_area_sqm" for f in room_quality(
        room(1200, "整套面积100平方米", floor_area_sqft=Decimal(2000))).features)


def test_only_room_scoped_area_compares_larger_room_and_provenance_survives_view():
    small, large = room(1200, "房间面积12平方米"), room(1400, "房间面积20平方米")
    assert ordered(small, large)[0].listing_id == large.listing_id
    card = ConversationTools.card(large)
    compact = model_tool_view({"listings": [card]})['listings'][0]
    feature = compact['room_quality']['features'][0]
    assert feature['quote'] == large.description[slice(*feature['span'])]
    assert feature['observation_id'] == str(large.observation_id)


def test_mixed_advert_conflict_and_negative_do_not_receive_positive_bonus():
    for text in ("无独卫，无窗", "no private bathroom, no window", "没有独立卫生间，没有窗"):
        assert not any(f.value is True for f in room_quality(room(1200, text)).features)
    for text in ("普通房有窗，主人房独卫", "另有一间有窗", "有窗。无窗"):
        assert not room_quality(room(1200, text)).features
    conflict = room(1200, "有窗独卫", advisor_evidence=CandidateEvidence(
        privacy="private_room", multiple_addresses=True))
    assert not room_quality(conflict).features


def test_private_bathroom_unknown_not_inferred_from_master_label():
    assert not room_quality(room(1400, "主人房 master room")).features
    row = room(1450, private_bathroom=True)
    assert room_quality(row).features[0].field == "private_bathroom"


def test_common_space_windows_and_future_wishes_are_not_room_quality():
    for text in ("客厅有窗", "kitchen with a window", "希望有独立卫生间", "计划有窗", "不是没有窗"):
        assert not room_quality(room(1400, text)).features


def test_comparison_contains_upgrade_and_economical_choice_without_quota_expansion():
    from api.domain.preference_identity import state_identity
    rows = list(ordered(room(1480, "有窗独卫"), room(1400, "有窗独卫"),
        room(1300, "有窗"), room(1200, "有窗"), room(800)))
    state = PreferenceState()
    tools = SimpleNamespace(state=state, search_identity=state_identity(state),
        search_result=SimpleNamespace(listings=rows), observations={},
        observed_listing_ids={r.listing_id for r in rows})
    ids = comparison_ids(SimpleNamespace(listing_ids=()), tools)
    assert len(ids) == 4 and rows[0].listing_id in ids and rows[-1].listing_id in ids


def test_over_budget_and_known_conflicts_not_promoted_as_comfort_upgrades():
    cheap, conflict = room(900), room(1600, "有窗独卫", hard_failure_reasons=(
        SimpleNamespace(code="BUDGET_FAILED"),))
    # Domain compatibility gates remain authoritative before quality.
    assert value_key(conflict)[0] is True
    assert ordered(cheap, conflict)[0].listing_id == cheap.listing_id


def test_unpriced_comfort_lead_is_discovered_but_not_promoted_to_budget_match():
    from api.domain.preference_identity import state_identity
    cheap = [room(n) for n in (800, 900, 1000, 1100)]
    pending = room(1400, "有窗独卫", advisor_evidence=CandidateEvidence(privacy="private_room"))
    rows = list(ordered(*cheap, pending))
    state = PreferenceState()
    tools = SimpleNamespace(state=state, search_identity=state_identity(state),
        search_result=SimpleNamespace(listings=rows), observations={},
        observed_listing_ids={r.listing_id for r in rows})
    ids = comparison_ids(SimpleNamespace(listing_ids=()), tools)
    assert pending.listing_id in ids and cheap[0].listing_id in ids and len(ids) == 4
    assert pending.advisor_evidence.monthly_status == "unknown"
