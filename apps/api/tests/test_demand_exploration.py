from decimal import Decimal

from test_advisor_ranking import inventory
from test_budget_room_quality import room

from api.domain.advisor_ranking import rank_search_result
from api.domain.preferences import PreferenceState, PreferenceValue
from api.domain.rental_candidate_evidence import CandidateEvidence
from api.domain.search import SearchReason
from api.services.search_locality import SearchLocality, locality_match


def state(priority=None):
    values=[PreferenceValue(field='destination.frequent',value='uTown',strength='hard',source_message_id='u',evidence_text='靠近uTown'),
            PreferenceValue(field='budget.max_monthly_sgd',value=1500,strength='hard',source_message_id='u',evidence_text='最多1500')]
    if priority:
        values.append(PreferenceValue(field='priority',value=priority,strength='soft',source_message_id='u',evidence_text='优先'+priority))
    return PreferenceState(values=tuple(values))


def nearby(row,code='DESTINATION_REFERENCE_NEARBY'):
    return row.model_copy(update={'match_reasons':(SearchReason(code=code,explanation='来源公共站点直线近，仅探索'),)})


def ranked(*rows,priority=None):
    return rank_search_result(state(priority),inventory(*rows)).listings


def test_nearby_pending_price_is_explored_before_remote_known_price_without_promotion():
    pending=nearby(room(1300,advisor_evidence=CandidateEvidence(privacy='private_room')))
    remote=room(900,'有窗，独立卫生间')
    result=ranked(remote,pending)
    assert result[0].listing_id==pending.listing_id
    assert pending.advisor_evidence.monthly_status=='unknown'
    assert not any(r.code=='COMMUTE_MATCH'for r in result[0].match_reasons)


def test_same_inventory_reverses_with_explicit_economy_and_comfort():
    local=nearby(room(1400,'有窗'))
    economical=room(800,'无窗')
    comfortable=room(1450,'有窗，独立卫生间')
    assert ranked(economical,comfortable,local)[0].listing_id==local.listing_id
    assert ranked(economical,comfortable,local,priority='price')[0].listing_id==economical.listing_id
    assert ranked(economical,comfortable,local,priority='comfort')[0].listing_id==comfortable.listing_id


def test_late_candidate_enters_front_without_price_floor_or_spending_reward():
    rows=[room(700+i)for i in range(120)]
    local=nearby(room(950,'有窗'))
    result=ranked(*rows,local)
    assert result[0].listing_id==local.listing_id and len(result)==121
    assert any(r.monthly_rent_sgd==Decimal(700)for r in result)
    cheap=nearby(room(1000,'有窗'))
    expensive=nearby(room(1490,'有窗'))
    assert ranked(expensive,cheap)[0].listing_id==cheap.listing_id


def test_daily_price_conflict_does_not_consume_near_monthly_comparison_front():
    hourly=nearby(room(100,advisor_evidence=CandidateEvidence(monthly_status='conflict',privacy='private_room')))
    monthly=room(1200,'有窗')
    assert ranked(hourly,monthly)[0].listing_id==monthly.listing_id


def test_cached_public_station_is_only_coarse_discovery_not_property_or_route():
    context=SearchLocality('unregistered office',(),latitude=1.30,longitude=103.77,
        station_points=(('CLEMENTI MRT STATION',1.31,103.765),))
    original=context
    code,explanation=locality_match(context,('CLEMENTI MRT STATION',),None)
    assert code=='DESTINATION_REFERENCE_NEARBY'and'不是房源坐标'in explanation
    assert context==original
    assert locality_match(context,('OTHER MRT STATION',),None) is None
    assert locality_match(context,('CLEMENTI MRT STATION',),(1.45,103.90)) is None
