"""SPEC-036 regressions: real domain translation/screening, no external services."""

from api.domain.preferences import PreferenceState, PreferenceValue
from api.services.rental_search import search_request_for_preferences


def preference(field, value, strength="hard"):
    return PreferenceValue(
        field=field,
        value=value,
        strength=strength,
        source_message_id="test-message",
        evidence_text=str(value),
    )


def request_for(*values):
    return search_request_for_preferences(PreferenceState(values=values))


def test_hard_transit_is_not_dropped():
    request = request_for(preference("transit.mrt", "必须靠近 MRT"))
    assert len(request.criteria) == 1
    assert request.criteria[0].kind == "HARD"


def test_soft_location_does_not_become_a_hard_filter():
    request = request_for(preference("location.area", "大巴窑", "soft"))
    assert request.locations == ()
    assert request.soft_locations == ("大巴窑",)


def test_chinese_furnishing_reaches_screening():
    request = request_for(preference("furnishing", "家具齐全"))
    assert len(request.criteria) == 1
    assert request.criteria[0].type == "accepted_furnished_statuses"
    assert request.criteria[0].target == ("furnished",)


from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_screening import evaluate, snapshot

from api.domain.furnishing import FURNISHING_ALIASES, normalize_furnishing
from api.domain.preferences import (
    PreferencePatch,
    PreferencePatchError,
    apply_preference_patch,
)
from api.domain.search import ListingSearchRequest
from api.services import search as search_service
from api.services.recommendations import RecommendationService
from api.services.rental_fallback import evidence_only_preference_fallback


@pytest.mark.parametrize("phrase,statuses", list(FURNISHING_ALIASES.items()))
@pytest.mark.parametrize(
    "actual", ["furnished", "partially_furnished", "unfurnished", None]
)
def test_all_furnishing_aliases_have_identical_typed_screening(
    phrase, statuses, actual
):
    state = PreferenceState(values=(preference("furnishing", phrase),))
    before = state.model_dump_json()
    request = search_request_for_preferences(state)
    compatibility = ListingSearchRequest(
        criteria=[
            {
                "criterion_id": "preference:furnishing",
                "kind": "HARD",
                "type": "furnishing_requirement",
                "target": phrase,
            }
        ]
    )
    assert request.criteria == compatibility.criteria
    selected = snapshot(
        furnished_status=("MISSING" if actual is None else "PRESENT", actual)
    )
    decision = evaluate(selected, request.criteria).decisions[0]
    assert decision.status == (
        "UNKNOWN"
        if actual is None
        else "HARD_PASS"
        if actual in statuses
        else "HARD_FAIL"
    )
    assert state.model_dump_json() == before


@pytest.mark.parametrize(
    "phrase",
    [
        "家具一般",
        "不要没有家具",
        "不一定要家具",
        "fully furnished or unfurnished",
        "不需要家具齐全",
    ],
)
def test_unknown_furnishing_is_pending_or_clarified_never_guessed(phrase):
    assert normalize_furnishing(phrase) is None
    result = evaluate(
        snapshot(), request_for(preference("furnishing", phrase)).criteria
    )
    assert result.overall_hard_outcome == "UNKNOWN"
    assert result.decisions[0].evidence.field == "furnishing"
    fallback = evidence_only_preference_fallback(
        message=phrase, client_message_id="m", state=PreferenceState()
    )
    assert not fallback.patch.operations
    assert fallback.patch.clarifications[0].field == "furnishing"
    with pytest.raises(PreferencePatchError, match="furnishing evidence"):
        apply_model(phrase, "furnishing", "furnished", "hard")


def fallback_state(message, state=None):
    state = state or PreferenceState()
    result = evidence_only_preference_fallback(
        message=message, client_message_id="m", state=state
    )
    return apply_preference_patch(
        state,
        result.patch,
        client_message_id="m",
        user_message=message,
        proposed_profile=result.profile,
    ).state


def apply_model(message, field, value, strength):
    patch = PreferencePatch(
        base_revision=0,
        operations=[
            {
                "op": "set",
                "field": field,
                "value": value,
                "strength": strength,
                "source_message_id": "m",
                "evidence_text": message,
            }
        ],
    )
    return apply_preference_patch(
        PreferenceState(),
        patch,
        client_message_id="m",
        user_message=message,
        proposed_profile=None,
    ).state


@pytest.mark.parametrize(
    "message,field,value,strength",
    [
        ("最好住大巴窑", "location.area", "大巴窑", "soft"),
        ("prefer Toa Payoh", "location.area", "Toa Payoh", "soft"),
        ("必须住大巴窑", "location.area", "大巴窑", "hard"),
        ("ideally near NUS", "destination.school", "NUS", "soft"),
        ("最好家具齐全", "furnishing", "家具齐全", "soft"),
        ("必须全套家具", "furnishing", "全套家具", "hard"),
        ("必须靠近 MRT", "transit.mrt", "必须靠近 MRT", "hard"),
        ("最好靠近 MRT", "transit.mrt", "最好靠近 MRT", "soft"),
        ("通勤最多30分钟", "commute.max_minutes", 30.0, "hard"),
    ],
)
def test_model_and_literal_fallback_preserve_strength(message, field, value, strength):
    fallback = fallback_state(message).values
    item = next(item for item in fallback if item.field == field)
    assert (item.value, item.strength, item.evidence_text) == (value, strength, message)
    model = apply_model(message, field, value, strength)
    assert model.values[0] == item
    if "最多" not in message:
        with pytest.raises(PreferencePatchError, match="strength"):
            apply_model(message, field, value, "soft" if strength == "hard" else "hard")


def test_explicit_cancellation_softening_and_neutral_followup_do_not_rewrite_other_fields():
    state = fallback_state("必须住大巴窑，家具齐全，必须靠近 MRT，通勤最多30分钟")
    changed = fallback_state("不需要家具要求了，取消 MRT 要求，取消通勤限制", state)
    assert [item.field for item in changed.values] == ["location.area"]
    assert changed.values[0] == next(
        item for item in state.values if item.field == "location.area"
    )
    softened = fallback_state("其他地方也可以，最好大巴窑", changed)
    assert softened.values[0].strength == "soft"
    followup = fallback_state("预算最多3000", softened)
    assert (
        next(item for item in followup.values if item.field == "location.area")
        == softened.values[0]
    )


def test_contradictory_location_strength_requires_clarification():
    result = fallback_state("必须最好住大巴窑")
    assert not result.values
    assert result.pending_clarifications[0].field == "location.area"
    with pytest.raises(PreferencePatchError):
        apply_model("必须最好住大巴窑", "location.area", "大巴窑", "soft")


def test_original_full_screenshot_conversation_remains_usable():
    state = PreferenceState()
    for message in [
        "一家三口想整租两房",
        "想住大巴窑附近，预算3000左右",
        "想住大巴窑附近，预算3000左右",
    ]:
        state = fallback_state(message, state)
    values = {item.field.value: item for item in state.values}
    assert values["bedrooms.minimum"].value == 2
    assert values["household.occupants"].value == 3
    assert values["location.area"].strength == "hard"
    assert values["budget.max_monthly_sgd"].strength == "soft"
    assert not state.pending_clarifications


@pytest.mark.parametrize(
    "strength,outcome", [("hard", "UNKNOWN"), ("soft", "NO_HARD_CRITERIA")]
)
@pytest.mark.parametrize(
    "field,value", [("transit.mrt", "near MRT"), ("commute.max_minutes", 30)]
)
def test_transit_evidence_is_typed_and_never_passed(field, value, strength, outcome):
    result = evaluate(
        snapshot(), request_for(preference(field, value, strength)).criteria
    )
    assert result.overall_hard_outcome == outcome
    decision = result.decisions[0]
    assert decision.status == "UNSUPPORTED"
    assert decision.evidence.field == field
    assert "待确认" in decision.explanation
    assert search_service._score_candidate(result, ()) <= Decimal(65)


def test_known_hard_failure_beats_unresolved_transit():
    request = request_for(
        preference("transit.mrt", "near MRT"),
        preference("budget.max_monthly_sgd", 3000),
    )
    assert evaluate(snapshot(), request.criteria).overall_hard_outcome == "HARD_FAIL"


@pytest.mark.parametrize(
    "route_state", ["absent", "current", "expired", "stale", "foreign"]
)
def test_reference_routes_never_discharge_hard_transit(route_state):
    from test_progressive_recommendations import _listing

    from api.domain.search import CandidateEligibility

    listing = _listing(eligibility=CandidateEligibility.NEEDS_CONFIRMATION, rent=2000)
    route = (
        None
        if route_state == "absent"
        else SimpleNamespace(
            id=uuid4(),
            queried_at=datetime.now(UTC),
            stale=route_state == "stale",
            expires_at=datetime.now(UTC)
            + timedelta(hours=-1 if route_state == "expired" else 1),
            user_id="other" if route_state == "foreign" else "owner",
        )
    )
    assert (
        RecommendationService._candidate(listing, route).category
        == "needs_confirmation"
    )


def test_cursor_binds_score_version(monkeypatch):
    request = ListingSearchRequest(soft_locations=("Toa Payoh",))
    old = search_service._request_fingerprint(request)
    cursor = search_service._encode_cursor(
        offset=1, catalog_revision="same", fingerprint=old
    )
    monkeypatch.setattr(search_service, "SEARCH_SCORE_VERSION", "m05-score-v1")
    with pytest.raises(search_service.SearchCursorError):
        search_service._decode_cursor(
            cursor,
            catalog_revision="same",
            fingerprint=search_service._request_fingerprint(request),
        )


@pytest.mark.parametrize("value", [[], {}, True, "", "a" * 241])
def test_raw_furnishing_compatibility_input_is_bounded(value):
    with pytest.raises(ValidationError):
        ListingSearchRequest(
            criteria=[
                {
                    "criterion_id": "f",
                    "kind": "HARD",
                    "type": "furnishing_requirement",
                    "target": value,
                }
            ]
        )


def test_route_lookup_keeps_owner_task_revision_and_expiry_guards(monkeypatch):
    session = MagicMock()
    session.scalars.return_value.all.return_value = []
    task_id = uuid4()
    session.get.return_value = SimpleNamespace(user_id="owner", task_id=task_id)
    monkeypatch.setattr(
        "api.services.advisor_routes.AdvisorRouteService.fence", lambda *_a, **_kw: True
    )
    RecommendationService(session)._routes(
        user_id="owner",
        task_id=task_id,
        revision=8,
        context={"batch_id": str(uuid4()), "cache_ids": [str(uuid4())]},
    )
    sql = str(session.scalars.call_args.args[0])
    for field in (
        "id",
        "user_id",
        "task_id",
        "preference_revision",
        "status",
        "stale",
        "expires_at",
    ):
        assert f"commute_route_cache.{field}" in sql


def test_route_lookup_without_exact_context_cannot_attach_reference_routes():
    session = MagicMock()
    assert (
        RecommendationService(session)._routes(
            user_id="owner", task_id=uuid4(), revision=8
        )
        == {}
    )
    session.scalars.assert_not_called()


def test_case_normalized_evidence_cannot_hide_soft_strength():
    patch = PreferencePatch(
        base_revision=0,
        operations=[
            {
                "op": "set",
                "field": "location.area",
                "value": "Toa Payoh",
                "strength": "hard",
                "source_message_id": "m",
                "evidence_text": "toa payoh",
            }
        ],
    )
    with pytest.raises(PreferencePatchError, match="strength"):
        apply_preference_patch(
            PreferenceState(),
            patch,
            client_message_id="m",
            user_message="prefer Toa Payoh",
            proposed_profile=None,
        )


@pytest.mark.parametrize("message", ["不要没有家具", "不一定要家具", "不需要家具齐全"])
def test_model_cannot_treat_furnishing_negation_as_cancellation(message):
    patch = PreferencePatch(
        base_revision=0,
        operations=[
            {
                "op": "remove",
                "field": "furnishing",
                "source_message_id": "m",
                "evidence_text": message,
            }
        ],
    )
    with pytest.raises(PreferencePatchError, match="cancellation is ambiguous"):
        apply_preference_patch(
            PreferenceState(),
            patch,
            client_message_id="m",
            user_message=message,
            proposed_profile=None,
        )


def test_furnishing_whitespace_and_unicode_are_normalized_without_losing_evidence():
    assert normalize_furnishing(" ＦＵＬＬＹ  ＦＵＲＮＩＳＨＥＤ ") == ("furnished",)
    state = fallback_state("prefer fully  furnished")
    assert state.values[0].evidence_text == "prefer fully  furnished"
    assert state.values[0].strength == "soft"


def test_registered_residence_alternatives_are_or_queries_not_one_concatenated_name():
    from api.domain.campus_references import NUS_QUERY, campus_query
    from api.domain.location_catalog import residential_alternatives
    for raw in ["金文泰、女皇镇", "Clementi or Queenstown"]:
        value = preference("location.area", raw, "hard")
        request = request_for(value)
        assert request.locations == residential_alternatives(raw)
        assert len(request.locations) == 2
        assert value.value == raw
    assert residential_alternatives("18 Penhas Road, Singapore 208182") == ("18 Penhas Road, Singapore 208182",)
    assert residential_alternatives("金文泰、未知街道") == ("金文泰、未知街道",)
    assert campus_query("NUS 主校区") == NUS_QUERY


def current_model(message, field, value, strength):
    patch = PreferencePatch(base_revision=0, operations=[{'op': 'set', 'field': field,
        'value': value, 'strength': strength, 'source_message_id': 'm', 'evidence_text': message}])
    return apply_preference_patch(PreferenceState(), patch, client_message_id='m',
        user_message=message, proposed_profile=None, strict_proposal=True).state


@pytest.mark.parametrize('message', ['公共交通30分钟以内', '通勤30分钟之内', 'within 30 minutes',
    '我在SMU上课，一个人住，想找独享单间，最高1400。比较重视住得舒服，公共交通30分钟以内，能正常做晚饭是必须的。',
    '最好有窗，公共交通30分钟以内'])
def test_unqualified_commute_upper_limit_is_not_a_soft_preference(message):
    good = current_model(message, 'commute.max_minutes', 30, 'hard')
    assert good.values[0].strength == 'hard'
    with pytest.raises(PreferencePatchError, match='strength'):
        current_model(message, 'commute.max_minutes', 30, 'soft')


@pytest.mark.parametrize('message', ['最好公共交通30分钟以内', '通勤30分钟左右', 'preferably within 30 minutes',
    '必须可以做饭，通勤30分钟左右', '有窗是必须的，最好通勤30分钟以内'])
def test_qualified_commute_target_remains_soft(message):
    assert current_model(message, 'commute.max_minutes', 30, 'soft').values[0].strength == 'soft'


@pytest.mark.parametrize('message', ['无所谓有窗', '不要求有窗', '无窗也可以', '有窗无所谓', 'a window is not required'])
def test_window_indifference_cannot_become_a_positive_mandatory_filter(message):
    with pytest.raises(PreferencePatchError):
        current_model(message, 'amenities', '有窗', 'hard')


@pytest.mark.parametrize('message', ['不要求独卫但有窗最好', 'no need for a private bathroom but prefer a window'])
def test_other_feature_negation_does_not_cancel_window_bonus(message):
    assert current_model(message, 'amenities', '有窗', 'soft').values[0].strength == 'soft'
