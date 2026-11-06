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


@pytest.mark.parametrize('stop', ['none', 'answered', 'declined', 'asked', 'unread', 'excluded', 'duplicate', 'not_near'])
def test_proximity_question_uses_current_source_frontier(monkeypatch, stop):
    from api.domain.search import SearchReason
    from api.services.rental_refinement import (
        proximity_question,
        refinement_requirement,
    )
    tools, rows, decisions = setup(monkeypatch)
    tools.state = PreferenceState(values=(preference(F.DESTINATION_SCHOOL, 'SMU'),))
    rows = [r.model_copy(update={'match_reasons': (SearchReason(
        code='DESTINATION_REFERENCE_NEARBY', explanation='Reference area, not measured commute'),)}) for r in rows]
    if stop == 'answered':
        tools.state.values += (preference(F.COMMUTE_MODE, 'walk'), preference(F.COMMUTE_MAX_MINUTES, 20))
    elif stop == 'declined':
        tools.state.consultation.acknowledgements = tuple(SimpleNamespace(field=f, status='declined')
            for f in (F.COMMUTE_MODE, F.COMMUTE_MAX_MINUTES))
    elif stop == 'asked':
        q = proximity_question(tools, rows, decisions)
        tools.progressive_question_history = (q.signature,)
        q2 = proximity_question(tools, rows, decisions)
        tools.progressive_question_history += (q2.signature,)
    elif stop == 'unread':
        tools.observed_listing_ids = set()
    elif stop == 'excluded':
        decisions = [d.model_copy(update={'eligibility': 'excluded'}) for d in decisions]
    elif stop == 'duplicate':
        monkeypatch.setattr('api.services.rental_ad_families.likely_advertisement_family', lambda a, b: True)
    elif stop == 'not_near':
        rows = [r.model_copy(update={'match_reasons': ()}) for r in rows]
    question = proximity_question(tools, rows, decisions)
    if stop != 'none':
        assert question is None
    else:
        assert question.target_fields == (F.COMMUTE_MODE,)
        assert '不等于实际通勤' in question.text
        assert refinement_requirement(SimpleNamespace(action='ask_user', question=question)).target_fields == (F.COMMUTE_MODE,)


@pytest.mark.parametrize('route_case', ['missing', 'estimate', 'over_limit', 'within_limit'])
def test_commute_measurement_is_not_an_advertisement_prerequisite(route_case):
    from datetime import UTC, datetime, timedelta

    from api.domain.preference_identity import state_identity
    from api.domain.rental_decision import (
        CandidateAssessmentContext,
        ValidatedRouteEvidence,
        assess_candidate,
        assessment_input,
    )
    from api.domain.screening import ScreeningCriterion
    _, row, _ = fixture()
    state = PreferenceState(values=(preference(F.COMMUTE_MAX_MINUTES, 30),))
    context = CandidateAssessmentContext(state=state, criteria=(ScreeningCriterion(
        criterion_id='preference:commute.max_minutes', type='commute.max_minutes', target=30, kind='HARD'),),
        owner_id='test-owner', task_id='test-task', catalog_revision='test-catalog')
    raw = assessment_input(row)
    if route_case != 'missing':
        now = datetime.now(UTC)
        route = ValidatedRouteEvidence(route_id='current-route', listing_id=raw.listing_id,
            observation_id=raw.observation_id, preference_identity=state_identity(state),
            owner_id=context.owner_id, task_id=context.task_id, catalog_revision=context.catalog_revision,
            scenario_identity_sha256='a'*64, status='available',
            total_seconds=2400 if route_case == 'over_limit' else 1200,
            basis='estimate' if route_case == 'estimate' else 'explicit',
            observed_at=now, expires_at=now+timedelta(minutes=10))
        raw = raw.model_copy(update={'validated_route_evidence': route})
    decision = assess_candidate(raw, context)
    rule = next(r for r in decision.screening_result.decisions if r.type == 'commute.max_minutes')
    if route_case == 'over_limit':
        assert rule.status.value == 'HARD_FAIL' and decision.eligibility == 'excluded'
    elif route_case == 'within_limit':
        assert rule.status.value == 'HARD_PASS'
    else:
        assert rule.status.value in {'UNKNOWN', 'UNSUPPORTED'}
        assert not any(c.field == 'commute.max_minutes' for c in decision.conditions)
        criterion = next(r for r in decision.candidate_evaluation.criteria if r.criterion == F.COMMUTE_MAX_MINUTES)
        assert criterion.result == 'unknown'
        assert decision.automatic_route == 'eligible_for_measurement'


def test_eligible_nearby_candidates_still_need_commute_preference(monkeypatch):
    from api.domain.preference_identity import state_identity
    from api.domain.search import SearchReason
    from api.services.rental_progressive_gate import current_plan
    tools, rows, decisions = setup(monkeypatch)
    tools.state = PreferenceState(values=(preference(F.DESTINATION_SCHOOL, 'SMU'),))
    rows = [r.model_copy(update={'match_reasons': (SearchReason(
        code='DESTINATION_REFERENCE_NEARBY', explanation='Area reference only'),)}) for r in rows]
    tools.search_result = tools.search_result.model_copy(update={'listings': tuple(rows)})
    tools.search_identity = state_identity(tools.state)
    by_id = {d.listing_id: d for d in decisions}
    tools.decision = lambda row: by_id[str(row.listing_id)]
    plan = current_plan(tools)
    assert plan.action == 'ask_user' and plan.question.target_fields == (F.COMMUTE_MODE,)
    assert len(plan.eligible_ids) == 4
