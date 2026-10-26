import pytest
from test_rental_constraint_fidelity import preference

from api.domain.preferences import PreferenceState
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.room_offer import private_room_default, provisional_private_candidate


def inspect(title, category=None, description="租金1200"):
    return inspect_candidate(
        title=title,
        description=description,
        listing_type="room",
        metadata={"source_details": {"category": category}},
    )


def test_real_jurong_east_single_room_quote_is_not_a_verified_monthly_price():
    facts = inspect(
        "裕廊东地铁站公寓单间",
        "单间租房",
        "公寓单间，可做夫妻房，也可供做两人间，租金1200",
    )
    assert facts.privacy == "private_room"
    assert facts.monthly_status == "unknown"
    assert provisional_private_candidate(facts)


@pytest.mark.parametrize('description', [
    '单间1300月租，只限一位女生，没有搭房!!!没有床位!!!',
    'private room 1300/month no bedspace, no sharing room',
    '不是床位，是独享普通房，月租1300',
    '没有床位，但有大普通房，1300一个月',
])
def test_negated_bed_or_sharing_is_not_a_positive_offer(description):
    facts = inspect('单女普通房', '单间租房', description)
    assert facts.privacy == 'private_room' and not facts.privacy_conflict


def test_an_actual_bed_offer_is_not_removed_by_an_unrelated_no_cooking_clause():
    facts = inspect('床位出租', '床位出租', '床位600/月，没有冷气，不可以煮饭')
    assert facts.privacy == 'bedspace'


@pytest.mark.parametrize(
    "title,category,expected",
    [
        ("招租", "床位出租", "bedspace"),
        ("搭房出租", None, "shared_room"),
        ("独享普通房", "单间租房", "private_room"),
    ],
)
def test_room_offers_are_not_equivalent_prices(title, category, expected):
    facts = inspect(title, category)
    assert facts.privacy == expected
    assert provisional_private_candidate(facts) == (expected == "private_room")


def test_conflicting_portal_category_never_proves_private_room():
    facts = inspect("公寓单间", "床位出租")
    assert facts.privacy == "unknown" and facts.privacy_conflict
    assert not provisional_private_candidate(facts)
    assert "privacy_conflict" not in facts.model_dump()


@pytest.mark.parametrize("budget", [500, 800, 1500, 2500])
def test_default_does_not_infer_intent_from_budget_threshold_or_write_preferences(
    budget,
):
    state = PreferenceState(
        revision=1, values=(preference("budget.max_monthly_sgd", budget),)
    )
    before = state.model_dump(mode="json")
    assert private_room_default(state)
    assert state.model_dump(mode="json") == before
    assert provisional_private_candidate(
        inspect("普通房每月450")
    )  # do not require spending ceiling


@pytest.mark.parametrize(
    "field,value",
    [
        ("rental.privacy", "bedspace"),
        ("rental.privacy", "shared_room"),
        ("rental.privacy", "any"),
        ("rental_mode", "whole_unit"),
        ("rental_mode", "any"),
        ("household.occupants", 3),
    ],
)
def test_explicit_offer_choice_and_family_override_provisional_default(field, value):
    state = PreferenceState(revision=1, values=(preference(field, value),))
    assert not private_room_default(state)


def test_platform_single_room_category_cannot_override_explicit_bed_or_shared_offer():
    assert inspect("裕廊东女搭房", "单间租房").privacy == "shared_room"
    assert inspect("主人房床位", "单间租房").privacy == "bedspace"


def test_multiple_address_quotes_do_not_buy_a_comparable_private_room():
    facts = inspect('BLK311/302出租', '单间租房', '普通房，邮编600311单人1200；另一套邮编600302两人800至1000，每月')
    assert facts.multiple_addresses and facts.monthly_status == 'conflict'
    assert not provisional_private_candidate(facts)
    assert 'multiple_addresses' not in facts.model_dump()
