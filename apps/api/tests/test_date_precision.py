from datetime import date

import pytest

from api.domain.date_precision import approximate_move_in, validate_move_in_precision
from api.domain.preferences import DateRange


def test_coarse_date_preserves_month_part_and_has_no_day_filter():
    expected={"year_month":"2026-11", "part":"middle"}
    assert approximate_move_in("预计下个月中入住",today=date(2026,10,25))==expected
    r=DateRange(approximate=expected)
    assert r.earliest is None and r.latest is None
    assert "11月中旬" in r.approximate.label()
    validate_move_in_precision(r.model_dump(mode="json"),"预计下个月中入住",today=date(2026,10,25))
    with pytest.raises(ValueError):validate_move_in_precision({"earliest":"2026-11-01","latest":"2026-11-30"},"预计下个月中入住",today=date(2026,10,25))
    with pytest.raises(ValueError):DateRange(approximate=expected,earliest="2026-11-15")


def test_original_clock_and_named_month_precision():
    assert approximate_move_in("early next month",today=date(2026,12,31))=={"year_month":"2027-01","part":"early"}
    assert approximate_move_in("明年3月下旬入住",today=date(2026,10,25))=={"year_month":"2027-03","part":"late"}
    assert approximate_move_in("mid November",today=date(2026,10,25))=={"year_month":"2026-11","part":"middle"}
    assert approximate_move_in("11月15日入住",today=date(2026,10,25)) is None


def test_unresolved_coarse_month_cannot_become_exact_bounds():
    for quote in ["中旬入住", "11月中旬或者12月中旬"]:
        with pytest.raises(ValueError):
            validate_move_in_precision({"earliest":"2026-11-01","latest":"2026-11-30"},quote,today=date(2026,10,25))
