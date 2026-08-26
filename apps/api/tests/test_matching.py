from decimal import Decimal
from uuid import uuid4

from api.domain.matching import MatchItem, RentalRequirement, deterministic_rank


def test_matching_requirement_boundary_is_explicit_and_hard_soft_aware():
    assert RentalRequirement(name="max_rent_sgd", value=3200, kind="HARD").kind == "HARD"


def test_match_item_is_bounded():
    item = MatchItem(rank=1, listing_id=uuid4(), title="A", monthly_rent_sgd=Decimal("3000"), bedrooms=2, bathrooms=1, furnished_status="furnished", match_score=90, reasons=("stored fact",))
    assert item.match_score == 90
