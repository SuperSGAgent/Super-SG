from uuid import uuid4

import pytest

from api.acquisition.service import acquisition_listing_type
from api.domain.listing_scope import source_scope
from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.screening import ScreeningResult
from api.services.rental_candidate_evidence import evidence_screening


def facts(category):
    return inspect_candidate(title='房源', description='每月800；代理也提供whole unit或room',
        listing_type='whole_unit', metadata={'source_details': {'category': category}})


def empty_screening():
    return ScreeningResult(listing_id=uuid4(), observation_id=uuid4(), rule_set_version='m05-search-v1',
        decisions=[], overall_hard_outcome='NO_HARD_CRITERIA',
        soft_summary={'match_count':0,'miss_count':0,'unknown_count':0,'unsupported_count':0})


def test_source_category_wins_over_agent_marketing_footer_for_new_capture():
    payload={'room_type':'单间租房','title':'招租','description':'Agent can find room or whole unit'}
    assert acquisition_listing_type(payload)=='room'
    assert source_scope({'source_details':{'category':'单间租房'}}).value=='room'


def test_legacy_whole_unit_label_cannot_admit_explicit_source_room():
    f=facts('单间租房')
    result=evidence_screening(empty_screening(),f,'whole_unit')
    assert result.overall_hard_outcome.value=='HARD_FAIL'
    assert result.decisions[-1].evidence.normalized_value=='room'
    assert result.decisions[-1].rule_id=='advisor.source_rental_scope.v1'
    assert 'source_scope' not in f.model_dump(mode='json')


@pytest.mark.parametrize('label',['unknown','a room or whole unit service',None])
def test_unknown_labels_do_not_become_inferred_scope_or_change_canonical_data(label):
    f=facts(label)
    assert f.source_scope.value=='unknown'
    assert not evidence_screening(empty_screening(),f,'whole_unit').decisions


def test_conflicting_source_labels_remain_unknown_not_pass():
    f=inspect_candidate(title='出租', description='每月3000',listing_type='whole_unit',
        metadata={'source_details':{'category':'whole_unit','labeled_fields':{'分类':'单间租房'}}})
    result=evidence_screening(empty_screening(),f,'whole_unit')
    assert f.source_scope.value=='conflict'
    assert result.overall_hard_outcome.value=='UNKNOWN'
