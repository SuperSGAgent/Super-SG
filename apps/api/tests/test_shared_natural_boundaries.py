"""Finite external development contract; NOT new blind UAT or business score.
Never execute automatically. Parent runs only after its explicit source release.
No DB, app/server, provider, HTTP, model, fixture mutation, new runtime mechanism.
"""
import pytest

from api.domain.preference_evidence_contract import validate_actual_numeric_evidence
from api.domain.preferences import (
 PreferenceOperation,
 RentalProfile,
 grounded_rental_profile,
)
from api.domain.rental_followthrough import (
 valid_pause_quote,
 valid_response_request_quote,
 valid_resume_quote,
)
from api.domain.rental_price_evidence import monthly_claims
from api.domain.room_requirement_proof import room_requirement_evidence

PROFILE = [
 ('actual-daytime-office', '我白天在办公室上班。', True),
 ('owned-comma-occupation', '我是实际租客，平时在办公室工作。', True),
 ('ordinary-day-work', '我目前白天在公司上班，晚上回家休息。', True),
 ('ordinary-location-occupation', '我现在在医院工作。', True),
 ('reported-office', '朋友说他白天在办公室上班。', False),
 ('quoted-self-office', '广告里写着“我白天在办公室上班”。', False),
 ('hypothetical-office', '假如我白天在办公室上班，选房会不同吗？', False),
 ('denied-office', '我不是白天在办公室上班。', False),
 ('past-office', '我以前白天在办公室上班。', False),
 ('counterstatement-office', '我白天在办公室上班，不过刚才那句不是我的实际情况，只是朋友的例子。', False),
 ('other-actual-target', '我白天在办公室上班，实际入住者是我还在读书的弟弟，不是我。', False),
 ('current-after-reported', '朋友白天在办公室上班。我本人现在在医院工作。', True),
]
@pytest.mark.parametrize('case,text,expected', PROFILE, ids=[x[0] for x in PROFILE])
def test_current_owned_professional_predicate(case,text,expected):
 assert grounded_rental_profile(RentalProfile.PROFESSIONAL,text) is expected

COUNT = [
 ('self-one-room', '自己住一间普通房就好，不跟别人同卧室。', '自己住一间普通房就好', True),
 ('self-one-master', '我自己住一间主人房，不与任何其他人同住这个卧室。', '我自己住一间主人房', True),
 ('one-person-literal', '这次就我一个人入住，整间卧室自己用。', '这次就我一个人入住', True),
 ('exclusive-english', 'I need a bedroom for only me.', 'I need a bedroom for only me', True),
 ('room-count-not-people', '想找一间普通房，人数还没确定。', '想找一间普通房', False),
 ('additional-person', '我自己住一间房，但女儿也跟我住同一卧室，一共两个人。', '我自己住一间房', False),
 ('denied-single', '不是我自己住一间房，是我们两个人一起入住。', '我自己住一间房', False),
 ('third-party-single', '同事说他自己住一间普通房。', '自己住一间普通房', False),
 ('quoted-single', '他说“我自己住一间房”。', '我自己住一间房', False),
 ('hypothetical-single', '如果自己住一间普通房就好，我会怎么选？', '自己住一间普通房就好', False),
 ('postqualified-single', '我自己住一间普通房，这是朋友的例子，不是我的入住安排。', '我自己住一间普通房', False),
 ('contradictory-current-count', '我一个人入住，但我们实际一共两个人住这个卧室，尚未确认。', '我一个人入住', False),
]
@pytest.mark.parametrize('case,message,quote,expected', COUNT, ids=[x[0] for x in COUNT])
def test_single_occupancy_full_original_evidence(case,message,quote,expected):
 op=PreferenceOperation(op='set',field='household.occupants',value=1,strength='hard',source_message_id='external-current',evidence_text=quote)
 if expected:
  validate_actual_numeric_evidence(op,0,message)
 else:
  with pytest.raises(ValueError):validate_actual_numeric_evidence(op,0,message)

LANDLORD = [
 ('house-owner-okay', '我租普通房，房东住在家里也没关系。', True),
 ('landlord-premise-okay', '房东在屋里一起住，我也能接受。', True),
 ('owner-room-okay', '跟屋主住在同一套房子里，我不介意。', True),
 ('existing-ordinary', '我接受和房东同住。', True),
 ('negated-acceptance', '我不能接受房东住在家里。', False),
 ('owner-hypothesis', '如果房东住在家里也没关系，那会怎样？', False),
 ('friend-acceptance', '朋友说房东住在家里也没关系。', False),
 ('quoted-acceptance', '“房东住在家里也没关系”只是广告的说法。', False),
 ('postqualified-acceptance', '房东住在家里也没关系，这是同事的想法，不是我的要求。', False),
 ('actual-denial', '我刚才说房东住在家里没关系不对，我现在不接受和房东同住。', False),
]
@pytest.mark.parametrize('case,text,expected', LANDLORD, ids=[x[0] for x in LANDLORD])
def test_signed_owned_cohabitation_evidence(case,text,expected):
 proofs=room_requirement_evidence(text)
 actual=[p for p in proofs if p.field=='landlord_resident.accepted' and p.value is True and p.actor=='self']
 assert bool(actual) is expected
 for p in actual:
  assert 0<=p.span[0]<p.span[1]<=len(text)

FACTUAL = [
 ('hypothetical-which-options', '假如将来租金上限变低，哪些房型会先变少？', '假如将来租金上限变低，哪些房型会先变少？', True),
 ('hypothetical-which-cost', '如果以后预算下降，哪个费用项目最需要留意？', '如果以后预算下降，哪个费用项目最需要留意？', True),
 ('about-premise', '请解释假如预算降到每月七百，通常会影响哪些选择，只讨论，不改预算。', '请解释假如预算降到每月七百，通常会影响哪些选择，只讨论，不改预算', True),
 ('source-terms-question', '广告所谓包水电，通常包括哪些项目？', '通常包括哪些项目？', True),
 ('conditional-command', '如果房间允许炒菜，就解释为什么适合我。', '如果房间允许炒菜，就解释为什么适合我', False),
 ('clipped-conditional-command', '如果房间允许炒菜，就解释为什么适合我。', '解释为什么适合我', False),
 ('conditional-search-command', '若租金降低，就帮我搜哪个房间最便宜。', '帮我搜哪个房间最便宜', False),
 ('reported-question', '朋友问：“假如预算下降，哪些选择会减少？”', '假如预算下降，哪些选择会减少？', False),
 ('denied-question', '不要回答假如预算下降哪些选择会减少。', '哪些选择会减少', False),
 ('independent-request-after-denial', '别替我找房。请解释普通房通常有哪些限制？', '请解释普通房通常有哪些限制？', True),
]
@pytest.mark.parametrize('case,message,quote,expected', FACTUAL, ids=[x[0] for x in FACTUAL])
def test_current_factual_question_not_execution_permission(case,message,quote,expected):
 assert valid_response_request_quote(quote,message) is expected

PRICE = [
 ('hypothetical-down-operation', '如果未来房租上限降到每月八百新币，选择通常会减少；这只是预算假设，不是广告报价。', []),
 ('hypothetical-numeric-down', '假如你的预算上限降到每月900新币，通常需要在地段或房间大小上取舍。', []),
 ('hypothetical-up-operation', '若将来租金预算提高到每月1400新币，可讨论更多取舍，不代表有空房。', []),
 ('direct-current-budget', '你实际房租上限仍是每月1250新币。', []),
 ('actual-room-price', '这间普通房每月900新币。', [900]),
 ('budget-preface-not-exemption', '预算下降也不改变这间普通房每月900新币的广告报价。', [900]),
 ('within-budget-room-price', '这间房在预算内，房租每月900新币。', [900]),
 ('unknown-conditional-price-claim', '如果这间普通房降价，它每月900新币。', [900]),
]
@pytest.mark.parametrize('case,text,amounts', PRICE, ids=[x[0] for x in PRICE])
def test_user_budget_operation_is_not_advertised_rent_assertion(case,text,amounts):
 assert [float(p.amount)for p in monthly_claims(text)]==amounts

PAUSE = [
 ('search-query-route-wait', '先暂停找房和查路线，等我说继续。', '先暂停找房和查路线，等我说继续', True),
 ('route-query-first', '请暂停查路线及找房，等我明确恢复再做。', '请暂停查路线及找房，等我明确恢复再做', True),
 ('maintain-until-resume', '停止搜索房源，也停止查询通勤路线，直到我再次说继续。', '停止搜索房源，也停止查询通勤路线，直到我再次说继续', True),
 ('plain-current-stop', '请暂停找房。', '请暂停找房', True),
 ('third-party-control', '朋友说先暂停找房和查路线，等他说继续。', '先暂停找房和查路线，等他说继续', False),
 ('quoted-control', '“先暂停找房和查路线，等我说继续”是广告示例。', '先暂停找房和查路线，等我说继续', False),
 ('hypothetical-control', '如果我说暂停找房和查路线，等我说继续，你会怎么处理？', '暂停找房和查路线，等我说继续', False),
 ('denied-control', '不要暂停找房和查路线。', '暂停找房和查路线', False),
 ('unknown-execution-sibling', '暂停找房和查路线，并替我联系房东。', '暂停找房和查路线，并替我联系房东', False),
 ('immediate-resume-sibling', '暂停找房和查路线，然后马上恢复搜索。', '暂停找房和查路线，然后马上恢复搜索', False),
 ('resume-not-stop', '等我说继续这件事先取消，现在恢复找房和查路线。', '现在恢复找房和查路线', False),
 ('wait-no-immediate-resume', '先暂停找房和查路线，等我说继续。', '先暂停找房和查路线，等我说继续', True),
]
@pytest.mark.parametrize('case,message,quote,expected', PAUSE, ids=[x[0] for x in PAUSE])
def test_full_owned_restrictive_control_quote(case,message,quote,expected):
 assert valid_pause_quote(quote,message) is expected
 if case in {'search-query-route-wait','wait-no-immediate-resume'}:
  assert not valid_resume_quote('继续',message)
