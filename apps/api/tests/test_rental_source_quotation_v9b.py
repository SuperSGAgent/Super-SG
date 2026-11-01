"""Independent evidence kinds: exact server quotation versus measured travel."""
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

import pytest
from test_continued_comparison_goal import pending_fixture
from test_rental_decision_pipeline import cooking_state
from test_rental_owned_comparison import factual_tools
from test_rental_response_delivery import historical_fixture
from test_rental_source_consultation import add_read, source_fixture
from test_source_purpose_claim_boundary_v8 import advert

from api.commute.answer_validation import validate_travel_answer
from api.domain.conversation_agent import AgentStep
from api.domain.rental_decision import decision_evidence
from api.services.conversation_agent import (
    bind_execution_evidence,
    delivery_rejection_diagnostic,
    validate_answer,
)
from api.services.rental_advice_delivery import source_advice_projection
from api.services.rental_owned_comparison import owned_source_comparison
from api.services.rental_requested_source_facets import requested_source_facets
from api.services.rental_response_delivery import retained_response_answer
from api.services.rental_source_consultation import source_consultation_quote
from api.services.rental_source_quotation import source_quotation_spans


def quoted_tools(*, chinese=True):
    tools, selected, other = pending_fixture()
    text = ('普通房不可以煮 ✔ 步行1分钟到车站 ✔ 到学校15分钟 ✔ 空调8小时 on timer extra $5/hour。'
        if chinese else 'No cooking ✔ walk 1 minute to station ✔ school 15 minutes ✔ AC 8 hours on timer extra $5/hour.')
    other = other.model_copy(update={'description': text,
        'advisor_evidence': advert(text, tags=('可煮',)).advisor_evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings': (selected, other)})
    tools.observations['ads']['listings'][-1]['description'] = text
    original = tools.decision(selected)
    other_decision = decision_evidence(other, cooking_state())
    tools.decision = lambda row: original if row.listing_id == selected.listing_id else other_decision
    if not chinese:
        tools.response_language = 'English'
        tools.message = 'Keep requirements and continue comparing rooms and journeys.'
    return tools, selected, other


def travel(answer, tools):
    validate_travel_answer(answer, tools, identity=tools.search_identity,
        source_quote_spans=source_quotation_spans(answer, tools))


@pytest.mark.parametrize('chinese', [True, False])
def test_normal_canonical_and_compiler_preserve_exact_incidental_ad_times(chinese):
    tools, selected, other = quoted_tools(chinese=chinese)
    before = deepcopy((tools.state, tools.observations))
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_travel_answer(answer, tools, identity=tools.search_identity)
    assert source_quotation_spans(answer, tools)
    travel(answer, tools)
    answer = bind_execution_evidence(answer, tools)
    validate_answer(answer, tools)
    assert '8' in answer.reply and 'timer' in answer.reply and '$5/hour' in answer.reply
    assert answer.listing_ids == (selected.listing_id,)
    assert str(other.listing_id) not in map(str, answer.listing_ids)
    assert (tools.state, tools.observations) == before


@pytest.mark.parametrize('change', ['append', 'quote', 'negation', 'citations', 'reference'])
def test_modified_full_payload_cannot_borrow_quote_authority(change):
    tools, row, _ = quoted_tools()
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    changes = {'append': {'reply': answer.reply + '步行99分钟到学校。'},
        'quote': {'reply': answer.reply.replace('1分钟', '2分钟')},
        'negation': {'reply': answer.reply.replace('不可以煮', '可以煮')},
        'citations': {'citations': ()}, 'reference': {'travel_references': ()}}[change]
    changed = answer.model_copy(update=changes)
    assert not source_quotation_spans(changed, tools)
    with pytest.raises(ValueError):
        travel(changed, tools)


@pytest.mark.parametrize('change', ['owner', 'task', 'epoch', 'catalog', 'observation', 'raw', 'inactive', 'source'])
def test_current_source_and_execution_context_cannot_change_after_issuance(change):
    tools, row, other = quoted_tools()
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    if change in {'owner', 'task', 'epoch'}:
        setattr(tools, {'owner': 'user_id', 'task': 'task_id', 'epoch': 'context_epoch_start_turn'}[change], uuid4())
    elif change == 'catalog':
        tools.observations['ads']['catalog_revision'] = 'foreign'
    elif change == 'source':
        tools.sources['ads']['tool'] = 'foreign'
    else:
        updated = other.model_copy(update={'observation': {'observation_id': uuid4()},
            'raw': {'description': other.description + 'changed'}, 'inactive': {'is_active': False}}[change])
        tools.search_result = tools.search_result.model_copy(update={'listings': (row, updated)})
    assert not source_quotation_spans(answer, tools)
    with pytest.raises(ValueError):
        travel(answer, tools)


@pytest.mark.parametrize('value', [True, 0.5, -1, 10**50])
def test_forged_internal_occurrence_coordinates_fail_closed(value):
    tools, row, _ = quoted_tools()
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    key, proof = next(iter(tools._source_quotation_attestations.items()))
    tools._source_quotation_attestations[key] = replace(proof,
        occurrences=(replace(proof.occurrences[0], source_start=value), *proof.occurrences[1:]))
    assert not source_quotation_spans(answer, tools)


def test_explicit_fake_measured_reference_inside_real_quote_is_not_quotation_evidence():
    tools, row, _ = quoted_tools()
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    start, _end, text = next(span for span in source_quotation_spans(answer, tools) if '1分钟' in span[2])
    offset = start + text.index('1分钟')
    ref = answer.travel_references[0].model_copy(update={
        'text': '1分钟', 'minutes': 1, 'reply_start': offset, 'reply_end': offset + 3,
        'source': 'ads'})
    changed = answer.model_copy(update={'travel_references': (*answer.travel_references, ref)})
    with pytest.raises(ValueError):
        travel(changed, tools)
    # Even the lower-level travel validator, given genuine quotation coverage
    # as a control, must independently reject an explicit fake measured ref.
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_travel_answer(changed, tools, identity=tools.search_identity,
            source_quote_spans=source_quotation_spans(answer, tools))


def test_quote_does_not_revive_actual_expired_route_or_changed_measurement():
    tools, row, _ = quoted_tools()
    answer = source_advice_projection(tools, listing_ids=(row.listing_id,)).answer
    tools.observations[answer.travel_references[0].source]['route']['expires_at'] = '2000-01-01T00:00:00+00:00'
    with pytest.raises(ValueError, match='EXPIRED'):
        travel(answer, tools)


def test_bare_quotes_and_intent_have_no_server_capability():
    tools, _, _ = quoted_tools()
    for intent in ('preview', 'advise'):
        answer = AgentStep(action='answer', intent=intent, reply='广告原文：“步行1分钟到学校”。')
        assert not source_quotation_spans(answer, tools)
        with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
            travel(answer, tools)


def test_original_paused_exact_scope_and_repeated_identical_source_occurrences():
    tools, rows = source_fixture()
    tools.message = '暂停，读取第一套、第二套广告原文。'
    text = '步行1分钟到车站。空调8小时 on timer extra $5/hour。禁止煮饭。'
    for row in rows:
        row.description = text
    for row in rows:
        add_read(tools, row)
    answer = source_consultation_quote(tools)
    assert answer and answer.listing_ids == tuple(row.listing_id for row in rows[:2])
    spans = source_quotation_spans(answer, tools)
    assert sum('步行1分钟' in text for _, _, text in spans) == 2
    travel(answer, tools)
    # A byte-identical source's occurrence cannot cover another source after
    # that source is no longer owned; both answer/proof stay immutable.
    tools.source_listing_ids['detail-' + str(rows[1].listing_id)] = set()
    assert not source_quotation_spans(answer, tools)


def test_owned_comparison_uses_same_occurrence_contract_not_intent_bypass():
    tools, rows = factual_tools()
    tools.baseline_listing_ids = tuple(row.listing_id for row in rows[:2])
    tools.historical_listing_ids = set(tools.baseline_listing_ids)
    tools.source_consultation_refs = tools.source_consultation_refs[:2]
    for row in rows[:2]:
        add_read(tools, row)
    answer = owned_source_comparison(tools)
    assert answer is not None and source_quotation_spans(answer, tools)
    travel(answer, tools)
    changed = answer.model_copy(update={'reply': answer.reply + '步行5分钟到学校。'})
    assert not source_quotation_spans(changed, tools)
    with pytest.raises(ValueError):
        travel(changed, tools)


@pytest.mark.parametrize('chinese', [True, False])
def test_explicit_facet_question_keeps_separate_full_ac_clause_without_admitting_source(chinese):
    tools, selected, other = quoted_tools(chinese=chinese)
    separate = ('普通房不可以煮 ✔ 步行1分钟到车站。空调每天限用8小时 on timer extra $5/hour。'
        if chinese else 'Common room: no cooking ✔ walk 1 minute to station. Aircon 8 hours per night on timer extra $5/hour.')
    other = other.model_copy(update={'description': separate,
        'advisor_evidence': advert(separate, tags=('可煮',)).advisor_evidence})
    chosen = tools.decision(selected)
    excluded = decision_evidence(other, cooking_state())
    tools.decision = lambda row: chosen if row.listing_id == selected.listing_id else excluded
    tools.search_result = tools.search_result.model_copy(update={'listings': (selected, other)})
    tools.observations['ads']['listings'][-1]['description'] = separate
    before = deepcopy(tools.state)
    generic = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    # The legacy English source-clause ledger may already include a subsequent
    # full-stop sentence in its exact cooking quote. Do not strip that quote or
    # change clause splitting to shorten it. No unasked separate facet is added.
    assert '空调使用原话' not in generic.reply and 'advertised AC usage' not in generic.reply
    tools.message += ('请说明其他已读来源的空调使用条件。' if chinese else
        ' Please compare the aircon usage terms of these read sources.')
    assert {request.feature for request in requested_source_facets(tools.message)} == {'air_conditioning'}
    answer = source_advice_projection(tools, listing_ids=(selected.listing_id,)).answer
    assert '8' in answer.reply and 'timer' in answer.reply and '$5/hour' in answer.reply
    assert '来源表述冲突' in answer.reply if chinese else 'Conflicting source reports' in answer.reply
    assert answer.listing_ids == (selected.listing_id,) and tools.state == before
    assert any('timer' in text and '$5/hour' in text for _, _, text in source_quotation_spans(answer, tools))
    validate_answer(bind_execution_evidence(answer, tools), tools)


@pytest.mark.parametrize('message', ['广告说“请说明空调条件”。', '假设请说明空调条件。',
    '不要说明空调条件。', 'Someone said compare aircon usage.',
    'Please do not compare aircon usage.', '“Please compare aircon usage.”'])
def test_facet_request_is_not_invented_from_report_quote_or_denial(message):
    assert requested_source_facets(message) == ()


def test_retained_factual_view_uses_same_proof_with_current_owner_fence():
    tools, selected, other = historical_fixture()
    view = tools.retained_response_evidence.view
    raw = '普通房不可以煮 ✔ 步行1分钟到车站。'
    other = other.model_copy(update={'description': raw,
        'advisor_evidence': advert(raw, tags=('可煮',)).advisor_evidence})
    prior = view.decision(selected)
    decision = decision_evidence(other, cooking_state())
    view.search_result = view.search_result.model_copy(update={'listings': (selected, other)})
    view.decision = lambda row: prior if row.listing_id == selected.listing_id else decision
    view.observations['ads']['listings'][-1]['description'] = raw
    answer = retained_response_answer(tools)
    assert answer and '步行1分钟' in answer.reply and not answer.listing_ids
    assert source_quotation_spans(answer, view, owner_tools=tools)
    validate_answer(answer, tools)
    tools.user_id = 'foreign-owner'
    assert not source_quotation_spans(answer, view, owner_tools=tools)


@pytest.mark.parametrize('exception', [ValueError('provider secret raw payload'),
    TypeError('anything'), ValueError('ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT: private details')])
def test_safe_rejection_diagnostic_never_serializes_exception_prose(exception):
    result = delivery_rejection_diagnostic(exception, stage='recovery_3')
    assert set(result) == {'stage', 'code', 'no_new_calls'}
    assert result['code'] in {'ANSWER.DELIVERY_VALIDATION_REJECTED', 'ANSWER.UNSUPPORTED_TRAVEL_MEASUREMENT'}
