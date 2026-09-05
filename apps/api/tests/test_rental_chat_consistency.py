from api.routes.rental_chat import (
    ChatMessage,
    RentalChatResponse,
    RentalConstraint,
    _restore_explicit_constraints,
)


def response_without_constraints() -> RentalChatResponse:
    return RentalChatResponse(
        reply="继续确认需求",
        model="test-model",
        profile="professional",
        constraints=[],
        ready=False,
    )


def test_restores_explicit_mrt_requirement_dropped_by_model() -> None:
    restored = _restore_explicit_constraints(
        [ChatMessage(role="user", content="地点不限，但必须靠近 MRT。")],
        response_without_constraints(),
    )

    assert restored.constraints[0].kind == "mrt"
    assert restored.constraints[0].strength == "hard"


def test_does_not_restore_cancelled_mrt_requirement() -> None:
    restored = _restore_explicit_constraints(
        [
            ChatMessage(role="user", content="必须靠近 MRT。"),
            ChatMessage(role="user", content="更正：不需要靠近 MRT。"),
        ],
        response_without_constraints(),
    )

    assert restored.constraints == []


def test_restores_explicit_media_requirement_and_respects_cancellation() -> None:
    required = _restore_explicit_constraints(
        [ChatMessage(role="user", content="只看有真实房间图片的房源。")],
        response_without_constraints(),
    )
    cancelled = _restore_explicit_constraints(
        [
            ChatMessage(role="user", content="必须给我看图片。"),
            ChatMessage(role="user", content="后来不需要图片了。"),
        ],
        response_without_constraints(),
    )

    assert required.constraints[0].kind == "media"
    assert required.constraints[0].value == "required"
    assert cancelled.constraints == []


def test_immediate_recommendation_with_location_does_not_require_budget() -> None:
    response = response_without_constraints()
    response.constraints = [
        RentalConstraint(
            kind="area",
            label="地点",
            value="18 Penhas Road, Lavender",
            strength="hard",
        )
    ]
    restored = _restore_explicit_constraints(
        [ChatMessage(role="user", content="18 Penhas Road 附近随便推荐一个，要有照片")],
        response,
    )

    assert restored.ready is True
    assert {item.kind: item.value for item in restored.constraints}[
        "rentalMode"
    ] == "any"
    assert {item.kind: item.value for item in restored.constraints}[
        "priority"
    ] == "flexible"


def test_flexible_answer_preserves_location_and_allows_any_rental_mode() -> None:
    current = [
        RentalConstraint(kind="area", label="地点", value="Lavender", strength="hard"),
        RentalConstraint(
            kind="budget",
            label="预算",
            value="1500",
            strength="hard",
            numericValue=1500,
        ),
    ]
    restored = _restore_explicit_constraints(
        [ChatMessage(role="user", content="都可以")],
        response_without_constraints(),
        current,
    )
    by_kind = {item.kind: item for item in restored.constraints}

    assert restored.ready is True
    assert by_kind["area"].value == "Lavender"
    assert by_kind["rentalMode"].value == "any"
    assert by_kind["priority"].value == "flexible"


def test_show_non_matching_results_softens_budget() -> None:
    current = [
        RentalConstraint(kind="area", label="地点", value="Lavender", strength="hard"),
        RentalConstraint(
            kind="budget",
            label="预算",
            value="1500",
            strength="hard",
            numericValue=1500,
        ),
    ]
    restored = _restore_explicit_constraints(
        [ChatMessage(role="user", content="可以，不符合要求的也给我看一下")],
        response_without_constraints(),
        current,
    )
    by_kind = {item.kind: item for item in restored.constraints}

    assert restored.ready is True
    assert by_kind["budget"].strength == "soft"


def test_photo_only_follow_up_preserves_search_context_and_runs_now() -> None:
    current = [
        RentalConstraint(kind="area", label="地点", value="Lavender", strength="hard"),
        RentalConstraint(kind="media", label="照片", value="required", strength="hard"),
    ]
    restored = _restore_explicit_constraints(
        [ChatMessage(role="user", content="先给我照片")],
        response_without_constraints(),
        current,
    )

    assert restored.ready is True
    assert {item.kind for item in restored.constraints} >= {"area", "media"}
