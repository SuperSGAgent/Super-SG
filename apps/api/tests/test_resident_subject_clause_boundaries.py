"""Residence actor slots stay local without weakening source ownership."""

import pytest

from api.domain.preference_evidence_contract import household_evidence_text
from api.domain.preferences import PreferenceOperation


@pytest.mark.parametrize(
    "message,accepted",
    [
        ("这次就我一个人入住，整间卧室自己用。", True),
        ("本次我一个人入住。", True),
        ("朋友这次一个人住。", False),
        ("这次朋友一个人住。", False),
        ("我是女生，朋友一个人住。", False),
        ("广告写着这次就我一个人入住。", False),
        ("如果这次就我一个人入住，应该怎么选？", False),
        ("我一个人住。刚才那句只是房源里的示例，不是我的实际情况。", False),
    ],
)
def test_literal_residence_keeps_subject_and_source_scope(message, accepted):
    operation = PreferenceOperation(
        op="set", field="household.occupants", value=1, strength="hard",
        source_message_id="current", evidence_text=message,
    )
    if accepted:
        household_evidence_text(operation, message)
    else:
        with pytest.raises(ValueError):
            household_evidence_text(operation, message)
