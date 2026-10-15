from api.domain.rental_candidate_evidence import inspect_candidate


def test_overnight_price_is_not_monthly():
    facts = inspect_candidate(
        title="主人房日租",
        description="两小时30，过夜60，24小时80",
        listing_type="room",
        metadata={},
    )
    assert facts.monthly_status == "conflict"


def test_bedspace_is_not_private_room():
    facts = inspect_candidate(
        title="金文泰男床位出租",
        description="四人间，一个人400",
        listing_type="room",
        metadata={},
    )
    assert facts.privacy == "bedspace"


def test_negation_and_both_lease_options_are_not_short_only():
    facts = inspect_candidate(
        title="独立普通房，不是床位",
        description="月租1500，长短租均可",
        listing_type="room",
        metadata={},
    )
    assert facts.privacy == "private_room"
    assert facts.monthly_status == "verified"
    assert not facts.short_only


def test_price_conflicts_are_not_used_to_fill_preview_cards():
    from test_rental_advisor_dialogues import complete, inventory

    from api.domain.rental_candidate_evidence import CandidateEvidence
    from api.services.rental_advisor import choose_decision

    result = inventory("pending", "pending", "pending")
    rows = list(result.listings)
    rows[0] = rows[0].model_copy(
        update={"advisor_evidence": CandidateEvidence(monthly_status="conflict")}
    )
    result = result.model_copy(update={"listings": tuple(rows)})
    decision = choose_decision(complete(), "先给我看看", result)
    assert len(decision.candidate_ids) == 2
    assert str(rows[0].listing_id) not in decision.candidate_ids
