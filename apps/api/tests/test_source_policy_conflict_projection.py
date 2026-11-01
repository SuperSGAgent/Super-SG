"""Source policy polarity is diagnostic, never a new personal-fit evaluator."""
from copy import deepcopy

import pytest
from test_owned_source_requested_rule_facts import rule_tools
from test_rental_advice_delivery import fixture
from test_source_verification_closure import source_tools

from api.domain.rental_candidate_evidence import SourceTagEvidence
from api.domain.rental_claim_projection import _source_terms, project_rental_claims
from api.services.conversation_agent import validate_answer
from api.services.rental_advice_delivery import source_bound_advice
from api.services.rental_completion import finalize_task_turn
from api.services.rental_owned_comparison import owned_source_comparison
from api.services.rental_source_verification import source_verification_projection


def projection(body, tags=()):
    tools, row, decision = fixture(quote='普通房单人900新币/月；'+body,
        offer_quote='普通房单人900新币/月', amount=900)
    evidence = tuple(SourceTagEvidence(quote=t, field=f'normalization_metadata.source_details.tags.{i}')
                     for i,t in enumerate(tags))
    from api.domain.rental_candidate_evidence import CandidateEvidence
    row = row.model_copy(update={'advisor_evidence':CandidateEvidence(source_tags=evidence)})
    decision = decision.model_copy(update={'source_tags':evidence})
    tools.search_result = tools.search_result.model_copy(update={'listings':(row,)})
    tools.decision = lambda _:decision
    return tools,row,project_rental_claims(row,decision)


@pytest.mark.parametrize('topic,negative,positive',[
    ('pets','禁止养宠物','可养宠物'),
    ('visitors','禁止访客','可带访客'),
    ('smoking','不允许抽烟','允许抽烟'),
    ('overnight_visitors','禁止访客过夜','允许访客过夜'),
])
def test_exact_opposite_source_policies_are_diagnostic_not_pass(topic,negative,positive):
    _tools,_row,p=projection(negative,(positive,))
    assert topic in p.conflicted_topics
    assert any(s.topic==topic and s.reason=='contradictory_source_reports' for s in p.topic_material_states)
    assert not any(t.topic==topic for t in p.validated_pass_terms)
    assert negative in p.conflict_text(topic) and positive in p.conflict_text(topic)
    _,_,known=projection(positive)
    assert topic not in known.conflicted_topics
    assert any(t.topic==topic and t.value=='positive' for t in known.source_terms)


@pytest.mark.parametrize('source',[
    '并非禁止养宠物','不是可养宠物','假如可养宠物','可养宠物吗？',
    '假如禁止养宠物','如果禁止养宠物','如果可养宠物','禁止养宠物吗？',
    'not a no-pets rule','pets allowed?', 'If pets are allowed',
])
def test_nonasserted_or_nested_denied_source_does_not_mint_polarity(source):
    terms=_source_terms((('description',source),),'oid',None)
    assert not any(t.topic=='pets' and t.value is not None for t in terms)


@pytest.mark.parametrize('source,topic',[
    ('不允许抽烟','smoking'),('No pets','pets'),('禁止访客过夜','overnight_visitors'),
    ('smoking not allowed','smoking'),
])
def test_actual_negative_permission_is_never_positive(source,topic):
    terms=_source_terms((('description',source),),'oid',None)
    assert not any(t.topic==topic and t.value=='positive' for t in terms)


def test_mention_unknown_does_not_count_as_opposite_and_same_clause_keeps_both():
    _,_,p=projection('禁止养宠物',('宠物',))
    assert 'pets' not in p.conflicted_topics
    _,_,p=projection('可养宠物但禁止养宠物')
    assert 'pets' in p.conflicted_topics
    assert {t.value for t in p.source_terms if t.topic=='pets'}=={'positive','negative'}


def test_shared_complete_occurrences_quoted_once_with_all_conflict_labels():
    rules='禁止煮饭 禁止养宠物 No pets ' + 'publisher full original condition ' * 24
    tools,row,p=projection(rules,('可煮','可养宠物'))
    before=deepcopy((tools.state,row,tools.observations))
    answer=source_bound_advice(tools,listing_ids=(row.listing_id,))
    assert answer is not None and len(answer.reply)<=4000
    assert answer.reply.count(rules)==1
    assert all(v in answer.reply for v in ('冲突（宠物要求）','冲突（做饭政策）','可养宠物','可煮'))
    assert '相关规定原话：“可养宠物”' not in answer.reply
    assert before==(tools.state,row,tools.observations)
    inspected=''.join(t.text for t in p.for_purpose('source_inspection'))
    assert '宠物要求' in inspected and '冲突' in inspected


def test_owned_source_comparison_uses_same_conflict_disposition_full_finalizer():
    tools,row=rule_tools('普通房900新币/月；只限一人入住；禁止煮饭 禁止养宠物 No pets。')
    row=row.model_copy(update={'advisor_evidence':row.advisor_evidence.model_copy(update={
        'source_tags':tuple(SourceTagEvidence(quote=t,field=f'normalization_metadata.source_details.tags.{i}')
                            for i,t in enumerate(('可煮','可养宠物')))})})
    tools.search_result=tools.search_result.model_copy(update={'listings':(row,)})
    # Same exact current observation and ownership are retained by the fixture.
    answer=owned_source_comparison(tools)
    assert answer is not None and '冲突（宠物要求）' in answer.reply
    assert '冲突（做饭政策）' in answer.reply
    finalized,_,proof=finalize_task_turn(tools)
    assert finalized.reply==answer.reply and proof['delivery_rejection'] is None
    validate_answer(finalized,tools)


def test_default_source_verification_preview_reports_all_conflicts():
    tools,ids=source_tools()
    row=tools.search_result.listings[0]
    from api.domain.rental_candidate_evidence import inspect_candidate
    description=row.description+'；禁止煮饭 禁止养宠物 No pets。'
    evidence=inspect_candidate(title=row.title,description=description,listing_type='room',metadata={})
    evidence=evidence.model_copy(update={'source_tags':tuple(SourceTagEvidence(quote=t,
        field=f'normalization_metadata.source_details.tags.{i}') for i,t in enumerate(('可煮','可养宠物')))})
    row=row.model_copy(update={'description':description,'advisor_evidence':evidence})
    # Preserve the existing current full-read search handle, update its exact
    # source bytes together with the canonical producer's source-tag evidence.
    tools.search_result=tools.search_result.model_copy(update={'listings':(row,)})
    for item in tools.observations['ads']['listings']:
        if item['listing_id']==str(row.listing_id): item['source_excerpt']=description
    from api.domain.rental_decision import (
        CandidateAssessmentContext,
        assess_candidate,
        assessment_input,
    )
    from api.domain.screening import ScreeningCriterion
    context=CandidateAssessmentContext(state=tools.state,requested_rental_mode='shared',
        owner_id=tools.user_id,task_id=str(tools.task_id),context_epoch='0',
        reports=tools.user_reports,catalog_revision='catalog-current',criteria=(
            ScreeningCriterion(criterion_id='preference:lease.term',type='lease.term',target='一年',kind='HARD'),))
    decisions=ids
    decisions[row.listing_id]=assess_candidate(assessment_input(row),context)
    view=source_verification_projection(tools)
    assert view is not None
    answer=view.answer
    assert '冲突（宠物要求）' in answer.reply and '冲突（做饭政策）' in answer.reply
    assert '相关规定原话：“可养宠物”' not in answer.reply
    validate_answer(answer,tools)


def test_long_two_family_source_preview_full_finalizer_retains_prices_and_all_policy_proof():
    from api.domain.rental_candidate_evidence import inspect_candidate
    from api.domain.rental_decision import (
        CandidateAssessmentContext,
        assess_candidate,
        assessment_input,
    )
    from api.domain.screening import ScreeningCriterion
    from api.services.rental_source_quotation import source_quotation_spans
    tools, decisions=source_tools()
    context=CandidateAssessmentContext(state=tools.state,requested_rental_mode='shared',
        owner_id=tools.user_id,task_id=str(tools.task_id),context_epoch='0',
        reports=tools.user_reports,catalog_revision='catalog-current',criteria=(
            ScreeningCriterion(criterion_id='preference:lease.term',type='lease.term',target='一年',kind='HARD'),))
    rules='禁止煮饭 禁止养宠物 No pets ' + 'complete publisher rule context ' * 12
    rows=[]
    for row in tools.search_result.listings:
        description=row.description+'；'+rules+'。'
        evidence=inspect_candidate(title=row.title,description=description,listing_type='room',metadata={})
        evidence=evidence.model_copy(update={'source_tags':tuple(SourceTagEvidence(quote=t,
            field=f'normalization_metadata.source_details.tags.{i}') for i,t in enumerate(('可煮','可养宠物')))})
        row=row.model_copy(update={'description':description,'advisor_evidence':evidence})
        decisions[row.listing_id]=assess_candidate(assessment_input(row),context)
        for item in tools.observations['ads']['listings']:
            if item['listing_id']==str(row.listing_id): item['source_excerpt']=description
        rows.append(row)
    tools.search_result=tools.search_result.model_copy(update={'listings':tuple(rows)})
    before=deepcopy((tools.state,decisions,tools.observations))
    answer,_,proof=finalize_task_turn(tools)
    assert proof['status']=='partial' and proof['delivery_rejection'] is None
    assert len(answer.listing_ids)==2 and len(answer.reply)<=4000
    assert 'S$980' in answer.reply and 'S$1180' in answer.reply
    assert answer.reply.count(rules)==2  # once per genuinely distinct source/room
    assert answer.reply.count('冲突（宠物要求）')==2
    assert answer.reply.count('冲突（做饭政策）')==2
    assert '相关规定原话：“可养宠物”' not in answer.reply
    assert not answer.travel_references and not answer.route_plans
    assert sum(rules in quote for _,_,quote in source_quotation_spans(answer,tools))==2
    validate_answer(answer,tools)
    assert before==(tools.state,decisions,tools.observations)
