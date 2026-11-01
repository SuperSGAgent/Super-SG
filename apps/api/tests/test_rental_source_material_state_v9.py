"""Source-material presentation authority, not new admission or provider rules."""
from copy import deepcopy

import pytest
from test_continued_comparison_goal import pending_fixture
from test_rental_card_fact_projection import fixture
from test_rental_decision_pipeline import cooking_state
from test_source_purpose_claim_boundary_v8 import advert

from api.domain.rental_candidate_evidence import SourceTagEvidence
from api.domain.rental_claim_projection import project_rental_claims
from api.domain.rental_decision import RentalCondition, decision_evidence
from api.services.recommendations import RecommendationService
from api.services.rental_advice_delivery import source_advice_projection


@pytest.mark.parametrize('body,tag', [
    ('不可以煮。', '可煮'), ('可以正常做饭。', 'No cooking'),
    ('No cooking allowed.', '可煮'), ('Cooking allowed.', '禁止煮饭'),
])
@pytest.mark.parametrize('chinese', [True, False])
def test_opposite_source_reports_are_source_pending_not_proven_incompatibility(body, tag, chinese):
    row = advert(body, tags=(tag,))
    decision = decision_evidence(row, cooking_state())
    before = row.model_dump_json(), decision.model_dump_json()
    projection = project_rental_claims(row, decision)
    cooking = [state for state in projection.topic_material_states if state.topic == 'cooking']
    assert len(cooking) == 1 and cooking[0].outcome == 'needs_source'
    assert cooking[0].reason == 'contradictory_source_reports'
    assert {term.field for term in cooking[0].evidence} == {
        'description', 'normalization_metadata.source_details.tags.0'}
    text = ''.join(projection.diagnostic_texts(chinese=chinese))
    assert body.rstrip('。.') in text and tag in text
    assert ('来源表述冲突' if chinese else 'Conflicting source reports') in text
    assert '与实际入住条件不符' not in text and 'conflicts with your actual requirements' not in text
    assert not any(outcome == 'conflict' for outcome, _ in projection.pending)
    assert (row.model_dump_json(), decision.model_dump_json()) == before
    # Admission is deliberately NOT relaxed, even though its presentation reason
    # has to distinguish an unresolved source policy from a proved restriction.
    assert projection.decision is decision


def test_true_unambiguous_conflict_stays_blocked_and_other_topic_is_independent():
    row = advert('不可以煮。只限女生。', tags=('禁止煮饭',))
    decision = decision_evidence(row, cooking_state(), reports=('我是男生。',))
    material = project_rental_claims(row, decision)
    states = {state.topic: state for state in material.topic_material_states}
    assert states['cooking'].outcome == states['occupant_gender'].outcome == 'conflict'
    assert material.material_eligibility == 'conflict'
    assert '做饭条件与实际入住条件不符' in ''.join(material.diagnostic_texts())
    other = row.model_copy(update={'advisor_evidence': row.advisor_evidence.model_copy(update={
        'source_tags': (SourceTagEvidence(field='normalization_metadata.source_details.tags.0', quote='可煮'),),
    })})
    changed = project_rental_claims(other, decision_evidence(other, cooking_state(), reports=('我是男生。',)))
    states = {state.topic: state for state in changed.topic_material_states}
    assert states['cooking'].outcome == 'needs_source'
    assert states['occupant_gender'].outcome == 'conflict'
    assert changed.material_eligibility == 'conflict'
    assert '入住者性别限制与实际入住条件不符' in ''.join(changed.diagnostic_texts())


@pytest.mark.parametrize('fault', ['wrong_span', 'foreign_reference', 'missing_span', 'missing_quote'])
def test_unproven_condition_cannot_be_rendered_as_confirmed_source_conflict(fault):
    row, decision = fixture('不可以煮。', field='cooking_allowed', topic='cooking',
                            quote='不可以煮', outcome='conflict')
    condition = decision.conditions[0]
    changes = {'wrong_span': {'span': (1, 5)},
        'foreign_reference': {'reference': 'observation:foreign:description'},
        'missing_span': {'span': None}, 'missing_quote': {'quote': '', 'span': None}}[fault]
    decision = decision.model_copy(update={'conditions': (condition.model_copy(update=changes),)})
    material = project_rental_claims(row, decision)
    assert material.topic_material_states[0].outcome == 'needs_source'
    text = ''.join(material.diagnostic_texts())
    assert '与实际入住条件不符' not in text and '规定原话' not in text
    assert decision.eligibility == 'excluded'  # canonical admission untouched


def test_multiple_offer_permission_does_not_grant_selected_room_cooking():
    row = advert('普通房不可以煮，另外主人房可以煮。')
    decision = decision_evidence(row, cooking_state())
    material = project_rental_claims(row, decision)
    assert material.material_eligibility == 'needs_source'
    assert all(state.outcome != 'conflict' for state in material.topic_material_states if state.topic == 'cooking')
    assert all(term.scope == 'unresolved_offer' for term in material.source_terms)
    assert not any('符合' in text for text in material.facts)


@pytest.mark.parametrize('body,tag', [('没有房东。', '无屋主同住'), ('No live-in landlord.', '无屋主同住')])
def test_owner_bare_semantic_aliases_collapse_in_ordinary_facts_not_evidence(body, tag):
    quote = body.rstrip('。.')
    row, decision = fixture(body, field='landlord_resident', topic='landlord_resident', quote=quote)
    row = row.model_copy(update={'advisor_evidence': row.advisor_evidence.model_copy(update={
        'source_tags': (SourceTagEvidence(field='normalization_metadata.source_details.tags.0', quote=tag),),
    })})
    decision = decision.model_copy(update={'conditions': (*decision.conditions, RentalCondition(
        topic='landlord_resident', outcome='pass', field='normalization_metadata.source_details.tags.0',
        quote=tag, span=(0, len(tag)), reference=f'observation:{row.observation_id}:normalization_metadata.source_details.tags.0'))})
    material = project_rental_claims(row, decision)
    before = deepcopy((material.terms, material.source_terms))
    assert len([text for text in material.facts if '广告注明屋主同住条件' in text]) == 1
    assert {t.field for t in material.terms if t.topic == 'landlord_resident'} == {
        'description', 'normalization_metadata.source_details.tags.0'}
    assert (material.terms, material.source_terms) == before
    slots = material.source_inspection_slots()
    assert any(tag in claim.text for claim in slots.facts)
    assert any(quote in claim.text for claim in slots.facts)


def test_qualified_owner_and_unrelated_ac_timer_fees_are_not_dedup_discarded():
    body = '无屋主同住（晚上10点至早上6点例外）。冷气晚上8小时 on timer（额外$5/hour）。'
    row, decision = fixture(body, field='landlord_resident', topic='landlord_resident', quote='无屋主')
    material = project_rental_claims(row, decision)
    assert any('晚上10点至早上6点例外' in text for text in material.facts)
    ac = next(t for t in material.source_terms if t.topic == 'aircon')
    assert '8小时' in ac.quote and 'on timer' in ac.quote and '$5/hour' in ac.quote
    assert row.description[slice(*ac.span)] == ac.quote


def test_personal_card_cannot_confirm_source_pending_and_source_only_is_unchanged():
    row = advert('不可以煮。', tags=('可煮',))
    row = row.model_copy(update={'eligibility': type(row.eligibility)('eligible'), 'advisor_group': 'primary'})
    decision = decision_evidence(row, cooking_state())
    before = row.model_dump_json(), decision.model_dump_json()
    card = RecommendationService._candidate(row, None, decision=decision)
    assert card.category == 'needs_confirmation'
    assert '来源表述冲突' in '\n'.join(card.unknowns)
    assert not any('来源表述冲突' in fact for fact in card.satisfied)
    assert '冲突' not in '\n'.join(card.tradeoffs)  # no proven same-topic incompatibility
    assert '符合' not in (card.why_suitable or '') or '不据此确认符合' in card.why_suitable
    inspection = RecommendationService._candidate(row, None, source_only=True, decision=decision)
    assert inspection.satisfied == () and inspection.why_suitable is None
    assert len(inspection.tradeoffs) == 1 and '来源表述冲突' in inspection.tradeoffs[0]
    assert (row.model_dump_json(), decision.model_dump_json()) == before


@pytest.mark.parametrize('chinese', [True, False])
def test_normal_and_recovery_shared_advice_use_material_state_not_raw_conflicts(chinese):
    tools, selected, other = pending_fixture()
    other = other.model_copy(update={'description': '普通房不可以煮。',
        'advisor_evidence': advert('普通房不可以煮。', tags=('可煮',)).advisor_evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings': (selected, other)})
    tools.observations['ads']['listings'][-1]['description'] = other.description
    chosen = tools.decision(selected)
    decision = decision_evidence(other, cooking_state())
    tools.decision = lambda row: chosen if row.listing_id == selected.listing_id else decision
    if not chinese:
        tools.response_language = 'English'
        tools.message = 'Keep the requirements and continue comparing the rooms and journeys.'
    before = deepcopy((tools.state, tools.observations))
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    assert ('来源表述冲突' if chinese else 'Conflicting source reports') in answer.reply
    assert '做饭条件与实际入住条件不符' not in answer.reply
    assert 'cooking terms conflicts with your actual requirements' not in answer.reply
    assert (tools.state, tools.observations) == before


def test_verified_hard_conflict_keeps_source_diagnostic_not_personal_selection():
    tools, selected, other = pending_fixture()
    text = '两个人住1200一个月，只限女生。'
    other = other.model_copy(update={'description': text})
    tools.search_result = tools.search_result.model_copy(update={'listings': (selected, other)})
    tools.observations['ads']['listings'][-1]['description'] = text
    start = text.index('只限女生')
    prior = tools.decision(selected)
    decision = tools.decision(other).model_copy(update={'eligibility': 'excluded',
        'automatic_route': 'excluded_known_conflict', 'price_issues': (),
        'conditions': (RentalCondition(topic='occupant_gender', outcome='conflict',
            field='description', quote='只限女生', span=(start, start + 4),
            reference=f'observation:{other.observation_id}:description'),)})
    tools.decision = lambda row: prior if row.listing_id == selected.listing_id else decision
    tools.observations.pop('other-route')
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    assert '入住者性别限制与实际入住条件不符' in answer.reply and '只限女生' in answer.reply
    assert answer.listing_ids == (selected.listing_id,) and len(answer.travel_references) == 1


def test_same_occurrence_owner_bullet_alias_collapses_even_when_room_scope_unresolved():
    text = '普通房1180，小房980/月。窗外绿景 ✔ 房间有窗户 ✔ 无屋主同住 ✔ 新装修。'
    row, decision = fixture(text, field='landlord_resident', topic='landlord_resident', quote='无屋主同住')
    # This is a source-fact alias-dedup unit, not a hand-built eligible verdict.
    # The normal producer legitimately emits one complete bullet occurrence.
    normal = project_rental_claims(row, decision)
    assert len([term for term in normal.terms if term.topic == 'landlord_resident']) == 1
    quote = '无屋主同住'
    start = text.index(quote)
    alias = RentalCondition(topic='landlord_resident', outcome='needs_source', field='description',
        quote=quote, span=(start, start + len(quote)), reference=f'observation:{row.observation_id}:description')
    decision = decision.model_copy(update={'conditions': (*decision.conditions, alias)})
    material = project_rental_claims(row, decision)
    assert any(term.scope == 'unresolved_offer' for term in material.terms)
    assert len([fact for fact in material.facts if '广告注明屋主同住条件' in fact]) == 1
    assert len([term for term in material.terms if term.topic == 'landlord_resident']) >= 2
    assert any('✔' in term.quote for term in material.terms)


def test_historical_and_owned_diagnostics_keep_source_ambiguity_and_independent_blocker():
    from test_rental_response_delivery import historical_fixture

    from api.services.rental_response_delivery import retained_response_answer
    tools, selected, other = historical_fixture()
    view = tools.retained_response_evidence.view
    row = other.model_copy(update={'description': '普通房不可以煮。只限女生。',
        'advisor_evidence': advert('普通房不可以煮。只限女生。', tags=('可煮',)).advisor_evidence})
    view.search_result = view.search_result.model_copy(update={'listings': (selected, row)})
    view.observations['ads']['listings'][-1]['description'] = row.description
    accepted = view.decision(selected)
    decision = decision_evidence(row, cooking_state(), reports=('我是男生。',))
    view.decision = lambda candidate: accepted if candidate.listing_id == selected.listing_id else decision
    answer = retained_response_answer(tools)
    assert '来源表述冲突' in answer.reply and '可煮' in answer.reply and '不可以煮' in answer.reply
    assert '做饭条件当时与已接受条件冲突' not in answer.reply
    assert '入住者性别限制当时与已接受条件冲突' in answer.reply
    assert '找房仍暂停' in answer.reply and not answer.listing_ids
