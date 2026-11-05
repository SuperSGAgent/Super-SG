from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_advice_delivery import fixture, preference

from api.domain.normalization import FieldStatus
from api.domain.preferences import PreferenceField as F
from api.domain.preferences import PreferenceState
from api.services.rental_refinement import refinement_question


def setup(monkeypatch):
    tools, row, decision = fixture()
    tools.state = PreferenceState()
    tools.progressive_question_history = ()
    rows, decisions = [], []
    for i, value in enumerate((True, True, False, False)):
        new = row.model_copy(update={'listing_id': uuid4(), 'observation_id': uuid4(),
            'title': f'Independent {i}', 'address': f'{i+10} Different Avenue',
            'private_bathroom': value, 'utilities_included': i == 0,
            'field_statuses': {'private_bathroom': FieldStatus.PRESENT,
                'utilities_included': FieldStatus.PRESENT}})
        rows.append(new)
        decisions.append(decision.model_copy(update={'listing_id': str(new.listing_id),
            'observation_id': str(new.observation_id)}))
    tools.observed_listing_ids = {r.listing_id for r in rows}
    monkeypatch.setattr('api.services.rental_advice_delivery._family_card_handle', lambda r, t: 'read-proof')
    return tools, rows, decisions


def test_maximum_pair_distinction_and_answered_preference(monkeypatch):
    tools, rows, decisions = setup(monkeypatch)
    q = refinement_question(tools, rows, decisions)
    assert q.target_fields == (F.PRIVATE_BATHROOM_REQUIRED,)
    assert len(q.candidate_ids) == 4 and len(q.source_references) == 4
    tools.state = PreferenceState(values=(preference(F.PRIVATE_BATHROOM_REQUIRED, True),))
    assert refinement_question(tools, rows, decisions).target_fields == (F.UTILITIES_INCLUDED_REQUIRED,)


@pytest.mark.parametrize('cause', ['unknown', 'conflict', 'unread', 'excluded', 'duplicate', 'asked', 'declined'])
def test_no_uninformative_or_unowned_question(monkeypatch, cause):
    tools, rows, decisions = setup(monkeypatch)
    # Restrict this scenario to a single potentially varying dimension.
    rows = [r.model_copy(update={'utilities_included': True}) for r in rows]
    if cause in {'unknown', 'conflict'}:
        rows = [r.model_copy(update={'field_statuses': {'private_bathroom':
            FieldStatus.MISSING if cause == 'unknown' else FieldStatus.AMBIGUOUS}}) for r in rows]
    elif cause == 'unread':
        tools.observed_listing_ids = set()
    elif cause == 'excluded':
        decisions = [d.model_copy(update={'eligibility': 'excluded'}) for d in decisions]
    elif cause == 'duplicate':
        monkeypatch.setattr('api.services.rental_ad_families.likely_advertisement_family', lambda a, b: True)
    elif cause == 'asked':
        tools.progressive_question_history = (refinement_question(tools, rows, decisions).signature,)
    else:
        tools.state.consultation.acknowledgements = (SimpleNamespace(field=F.PRIVATE_BATHROOM_REQUIRED, status='declined'),)
    assert refinement_question(tools, rows, decisions) is None


def test_index_receipt_does_not_shadow_later_full_detail():
    from api.services.rental_advice_delivery import _family_card_handle
    tools, row, _ = fixture()
    index = tools.observations['ads']['listings'][0]
    tools.observations['ads']['candidate_index'] = [index]
    tools.observations['ads']['listings'] = []
    tools.sources['detail'] = {'tool': 'listings.detail'}
    tools.source_listing_ids['detail'] = {row.listing_id}
    tools.observations['detail'] = {'tool': 'listings.detail', 'status': 'succeeded',
        'catalog_revision': tools.search_result.projection.catalog_revision,
        'binding': {'task_id': str(tools.task_id)},
        'listing': {**index, 'description': row.description}}
    assert _family_card_handle(row, tools) == 'detail'
    tools.observations['detail']['catalog_revision'] = 'stale'
    assert _family_card_handle(row, tools) is None
