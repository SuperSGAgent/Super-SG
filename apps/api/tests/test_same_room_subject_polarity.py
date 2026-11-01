"""A sharing relation, not every subsequent residence verb, refutes single use."""
import pytest

from api.domain.preference_evidence_contract import validate_actual_numeric_evidence
from api.domain.preferences import PreferenceOperation


@pytest.mark.parametrize('tail,allowed', [
    ('自己仍住这间卧室。', True),
    ('我也会住这间卧室。', True),
    ('只是我自己住这间卧室。', True),
    ('我共用这间卧室。', False),
    ('另一个人住同一间卧室。', False),
    ('我不跟别人共用这间卧室。', True),
    ('我不能接受和别人共用这间卧室。', True),
    ('我不介意和别人共用这间卧室。', False),
    ('如果同事与我共用这间卧室，那只是举例。', True),
])
def test_full_report_same_bedroom_relation_requires_actual_extra_occupancy(tail, allowed):
    quote = '我自己住一间房'
    message = quote + '。' + tail
    op = PreferenceOperation(op='set', field='household.occupants', value=1,
        strength='hard', source_message_id='current', evidence_text=quote)
    if allowed:
        validate_actual_numeric_evidence(op, 0, message)
    else:
        with pytest.raises(ValueError):
            validate_actual_numeric_evidence(op, 0, message)
