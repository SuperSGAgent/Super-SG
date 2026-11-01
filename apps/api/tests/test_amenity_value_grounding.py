"""Independently preauthored whole-value evidence, with source spans per atom."""
import json
from pathlib import Path

import pytest
from test_model_preferences import apply
from test_rental_decision_pipeline import room

from api.domain.preferences import PreferenceOperation
from api.domain.rental_amenity_requirements import ground_accepted_amenity_value
from api.domain.rental_decision import decision_evidence

GOLD = json.loads((Path(__file__).parent/'fixtures/accepted_amenity_value_grounding_gold.json').read_text())
CASES = [dict(case, variant=index, **variant) for case in GOLD['cases'] for index,variant in enumerate(case.get('variants',[{}]))]


@pytest.mark.parametrize('case', CASES, ids=lambda c:c['id']+str(c['variant']))
def test_independent_whole_value_grounding(case):
    accept = case['id'] in {'V04','V05'} or case['id']=='V08' and case['variant']==0
    operation=('amenities',case['proposed_value'],case['strength'],case['selected_quote'])
    if not accept:
        with pytest.raises(ValueError,match='amenity'):
            apply(case['message'],[operation])
        return
    state=apply(case['message'],[operation])
    saved=state.values[0]
    assert saved.value==case['proposed_value']
    assert case['message'][slice(*saved.evidence_span)]==saved.evidence_text==case['selected_quote']
    op=PreferenceOperation(op='set',field='amenities',value=case['proposed_value'],strength=case['strength'],
        source_message_id='current',evidence_text=case['selected_quote'])
    proofs=ground_accepted_amenity_value(op,0,case['message'])
    assert proofs
    for proof in proofs:
        assert case['message'][slice(*proof.source_span)]==proof.source_quote
    r=room(description='房间有空调，晚上只开8小时。')
    conditions=[c for c in decision_evidence(r,state).conditions if c.topic=='room_amenity']
    assert any(c.outcome=='conflict' for c in conditions) if case['id']=='V04' else any(c.outcome=='needs_source' for c in conditions)


@pytest.mark.parametrize('message,value,quote,accept',[
    ('必须有空调','有冷气','必须有空调',True),
    ('必须有窗户','带窗','必须有窗户',True),
    ('必须有游泳池','游泳池和冰箱','必须有游泳池',False),
    ('必须有冰箱','洗衣机','必须有冰箱',False),
    ('有窗比较好','有窗和游泳池','有窗比较好',False),
    ('需要swimming pool','swimming pool','需要swimming pool',True),
    ('需要pool table','pool','需要pool table',False),
    ('卧室必须有冷气，我每天工作24小时','必须有冷气并允许全天24小时使用','卧室必须有冷气，我每天工作24小时',False),
    ('卧室必须有冷气。假如需要游泳池再说','必须有冷气和游泳池','卧室必须有冷气。假如需要游泳池再说',False),
    ('必须有冷气，但是不需要游泳池','必须有冷气和游泳池','必须有冷气，但是不需要游泳池',False),
])
def test_grounding_is_not_ac_switch_or_whole_string_equality(message,value,quote,accept):
    operation=('amenities',value,'soft' if '比较好' in message else 'hard',quote)
    if accept:
        state=apply(message,[operation])
        assert state.values[0].value==value
        if 'pool' in value:
            assert decision_evidence(room(description='有空调'),state).eligibility!='eligible'
    else:
        with pytest.raises(ValueError,match='amenity'):
            apply(message,[operation])


@pytest.mark.parametrize('message,value',[
    ('卧室不能有冷气','卧室必须有冷气'),
    ('卧室没有冷气','卧室必须有冷气'),
    ('必须有冷气，不允许全天24小时使用','必须有冷气并允许全天24小时使用'),
])
def test_value_cannot_reverse_owned_facility_or_usage_polarity(message,value):
    with pytest.raises(ValueError,match='amenity'):
        apply(message,[('amenities',value,'hard',message)])


@pytest.mark.parametrize('device',['洗衣机','某种设备'])
def test_cannot_borrow_other_equipment_usage_for_user_aircon_requirement(device):
    message=f'卧室必须有冷气，{device}允许全天24小时使用'
    with pytest.raises(ValueError,match='amenity'):
        apply(message,[('amenities','卧室必须有冷气，并且必须允许全天24小时使用','hard',message)])


@pytest.mark.parametrize('device',['洗衣机','某种设备'])
def test_same_equipment_usage_scope_in_source_facts(device):
    state=apply('必须有冷气并允许全天24小时使用',[('amenities','必须有冷气并允许全天24小时使用','hard','必须有冷气并允许全天24小时使用')])
    r=room(description=f'房间有空调，{device}允许全天24小时使用。')
    conditions=decision_evidence(r,state).conditions
    assert next(c.outcome for c in conditions if c.required_value=='aircon_24_hour_use')=='needs_source'


@pytest.mark.parametrize('person',['其他人','别人'])
def test_true_third_party_never_becomes_owned_amenity_from_lexical_fix(person):
    message=f'{person}说必须有冷气，我先转述'
    with pytest.raises(ValueError,match='amenity'):
        apply(message,[('amenities','必须有冷气','hard',message)])
