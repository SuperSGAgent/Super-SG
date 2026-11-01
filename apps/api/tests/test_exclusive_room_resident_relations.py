"""Independent finite closure to the observed draft's person/room relation gap.
Pure only; run against an explicitly hash-pinned draft with import provenance.
"""
import pytest

from api.domain.preference_evidence_contract import validate_actual_numeric_evidence
from api.domain.preferences import PreferenceOperation

CASES=[
 ('actual-other-tenant-same-bedroom','我自己住一间普通房，还会有一位租客与我共用这间卧室。','我自己住一间普通房',False),
 ('actual-colleague-same-bedroom','我自己住一间房，我同事也会与我共用这间卧室。','我自己住一间房',False),
 ('roommate-other-bedroom','我自己住一间房，室友住另一间卧室。','我自己住一间房',True),
 ('owner-other-bedroom','我自己住一间房，房东住另一间卧室。','我自己住一间房',True),
 ('another-person-co-occupies','我自己住一间房，还会有另一人跟我合住这间卧室。','我自己住一间房',False),
 ('friend-different-unit','我自己住一间房，朋友住另一个单元，并不同住。','我自己住一间房',True),
 ('visitor-not-resident','我自己住一间房，同事只是来作客，不会在这里入住。','我自己住一间房',True),
 ('actual-family-same-bedroom','我自己住一间房，家人会和我同住这间卧室。','我自己住一间房',False),
]
@pytest.mark.parametrize('case,message,quote,expected',CASES,ids=[r[0]for r in CASES])
def test_current_user_party_count_is_same_bedroom_relation_not_cohabitation_keyword(case,message,quote,expected):
 op=PreferenceOperation(op='set',field='household.occupants',value=1,strength='hard',source_message_id='independent-current',evidence_text=quote)
 if expected:validate_actual_numeric_evidence(op,0,message)
 else:
  with pytest.raises(ValueError):validate_actual_numeric_evidence(op,0,message)
