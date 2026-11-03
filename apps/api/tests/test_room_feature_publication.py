"""Settled comfort prose cannot override the existing source disposition."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_owned_source_requested_rule_facts import rule_tools
from test_rental_advice_delivery import fixture

from api.domain.rental_candidate_evidence import SourceTagEvidence
from api.domain.rental_claim_projection import project_rental_claims
from api.domain.rental_room_facets import (
    published_room_comparison_facets,
    room_comparison_facets,
)
from api.domain.room_quality import published_room_quality
from api.services.conversation_agent import validate_answer
from api.services.rental_advice_comparison import comparison_text
from api.services.rental_completion import finalize_task_turn


def aircon_row(body='没有冷气', tag='空调房'):
    tools,row,decision=fixture(quote='普通房单人900新币/月；'+body,
        offer_quote='普通房单人900新币/月',amount=900)
    from api.domain.rental_candidate_evidence import CandidateEvidence
    tags=() if tag is None else (SourceTagEvidence(quote=tag,field='normalization_metadata.source_details.tags.0'),)
    row=row.model_copy(update={'advisor_evidence':CandidateEvidence(source_tags=tags)})
    decision=decision.model_copy(update={'source_tags':tags})
    return tools,row,decision


def test_conflicted_source_tag_cannot_reappear_as_settled_tradeoff():
    _,row,decision=aircon_row()
    raw=room_comparison_facets(row)
    before=deepcopy((raw,row,decision))
    shown=published_room_comparison_facets(row,decision=decision)
    assert next(f for f in raw if f.feature=='air_conditioning').status=='absent'
    ac=next(f for f in shown if f.feature=='air_conditioning')
    assert ac.status=='conflict' and ac.value is None
    assert ac.evidence==next(f for f in raw if f.feature=='air_conditioning').evidence
    text=comparison_text([(row,decision,'source',None,None)]*2)
    assert '空调原文互相矛盾' in text
    assert '广告明确写没有空调' not in text and '广告明确写有空调' not in text
    assert before==(raw,row,decision)


@pytest.mark.parametrize('body,status,value',[('房间有空调','present',True),('没有冷气','absent',False),
    ('房间有窗','unknown',None)])
def test_unconflicted_produced_aircon_and_window_facts_remain_unchanged(body,status,value):
    _,row,decision=aircon_row(body,tag=None)
    raw=room_comparison_facets(row)
    assert published_room_comparison_facets(row,decision=decision)==raw
    ac=next(f for f in raw if f.feature=='air_conditioning')
    assert (ac.status,ac.value)==(status,value)


def test_generic_publication_fence_handles_other_topics_and_unresolved_scope():
    _,row,decision=aircon_row()
    material=project_rental_claims(row,decision)
    assert material.feature_publication_status('air_conditioning','absent')=='conflict'
    unknown=SimpleNamespace(scope='unresolved_offer')
    for name in ('window','private_bathroom','bed_size','fan','room_area_sqm'):
        assert material.feature_publication_status(name,'present',evidence=(unknown,))=='unknown'
    assert material.feature_publication_status('window','present',evidence=(SimpleNamespace(scope='selected_room'),))=='present'


def test_owned_current_scope_conflict_survives_full_finalizer_and_validation():
    tools,row=rule_tools('普通房900新币/月；只限一人入住；没有冷气；房间有窗。')
    tags=(SourceTagEvidence(quote='空调房',field='normalization_metadata.source_details.tags.0'),)
    row=row.model_copy(update={'advisor_evidence':row.advisor_evidence.model_copy(update={'source_tags':tags})})
    tools.search_result=tools.search_result.model_copy(update={'listings':(row,)})
    answer,_,proof=finalize_task_turn(tools)
    assert proof['delivery_rejection'] is None and len(answer.reply)<=4000
    assert '冲突（空调使用说明）' in answer.reply
    assert '没有冷气' in answer.reply and '空调房' in answer.reply
    assert '广告明确写没有空调' not in answer.reply
    assert published_room_quality(row,decision=tools.decision(row)).features
    validate_answer(answer,tools)


def test_identityless_raw_utility_does_not_grant_publication_or_borrow_foreign_decision():
    _,row,decision=aircon_row('有空调；房间有窗',tag=None)
    raw=SimpleNamespace(title=row.title,description=row.description,
        observation_id=row.observation_id,advisor_evidence=row.advisor_evidence,private_bathroom=None)
    assert next(f for f in room_comparison_facets(raw) if f.feature=='air_conditioning').status=='present'
    assert all(f.status=='unknown' for f in published_room_comparison_facets(raw))
    assert not published_room_quality(raw).features
    foreign=decision.model_copy(update={'listing_id':'foreign'})
    assert all(f.status=='unknown' for f in published_room_comparison_facets(row,decision=foreign))
    assert not published_room_quality(row,decision=foreign).features
