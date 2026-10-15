from api.domain.preferences import PreferenceState, PreferenceValue


def consultation_options(*args, **kwargs):
    from api.domain.rental_advisor import consultation_options as decide

    return decide(*args, **kwargs)


def state(**values):
    names = {
        "area": "location.area",
        "budget": "budget.max_monthly_sgd",
        "mode": "rental_mode",
        "privacy": "rental.privacy",
        "people": "household.occupants",
        "bedrooms": "bedrooms.minimum",
    }
    return PreferenceState(
        values=tuple(
            PreferenceValue(
                field=names[k],
                value=v,
                strength="hard",
                source_message_id="m",
                evidence_text=str(v),
            )
            for k, v in values.items()
        )
    )


def test_three_fields_do_not_prove_private_room_requirements_ready():
    result = consultation_options(
        state(area="NUS", budget=1500, mode="shared"), message="租一个房间"
    )
    assert not result.can_recommend
    assert result.questions[0].field.value == "rental.privacy"


def test_sufficient_family_does_not_get_a_fixed_questionnaire():
    result = consultation_options(
        state(area="Clementi", budget=3000, mode="whole_unit", people=3, bedrooms=2),
        message="价格优先",
    )
    assert result.can_recommend
    assert not result.blockers


def test_preview_does_not_clear_unresolved_requirements():
    source = state(area="NUS")
    result = consultation_options(source, message="先给我看几套")
    assert result.preview_requested
    assert not result.can_recommend
    assert len(source.values) == 1


def test_existing_gate_must_not_recommend_ambiguous_room():
    from api.services.rental_preferences import consultation_decision

    assert not consultation_decision(
        state(area="NUS", budget=1500, mode="shared"), message="租一个房间"
    ).ready
