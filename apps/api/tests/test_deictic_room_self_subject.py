import pytest

from api.domain.preference_evidence_contract import validate_actual_numeric_evidence
from api.domain.preferences import PreferenceOperation

CASES=[
 ('self-explicit-single','我一个人住这间卧室。',True),
 ('self-alone','我独自住这间卧室。',True),
 ('only-self','只有我住这间卧室。',True),
 ('same-generic-classifier','另一位租客跟我共用同一个卧室。',False),
 ('this-generic-classifier','同事也会入住这个房间。',False),
 ('original-same-room','同事会共用这间卧室。',False),
]
@pytest.mark.parametrize('case,tail,expected',CASES,ids=[r[0]for r in CASES])
def test_same_room_person_polarity_and_deictic_classifier(case,tail,expected):
 quote='我自己住一间房';text=quote+'。'+tail
 op=PreferenceOperation(op='set',field='household.occupants',value=1,strength='hard',source_message_id='independent',evidence_text=quote)
 if expected:validate_actual_numeric_evidence(op,0,text)
 else:
  with pytest.raises(ValueError):validate_actual_numeric_evidence(op,0,text)
