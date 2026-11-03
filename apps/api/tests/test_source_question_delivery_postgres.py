"""One real scoped detail read must answer, preserve needs and replay exactly."""
import json
import os
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
import test_owned_universal_choice_projection_postgres as initial_module
from rental_chat_test_support import USER_ID
from sqlalchemy import select
from test_conversation_agent_postgres import post, postgres_engine  # noqa: F401
from test_original_compositional_need_grammar_postgres import (
    no_external_http_before_app_fixture,  # noqa: F401
)
from test_original_source_selector_frame import MESSAGE, QUOTE
from test_owned_universal_choice_projection_postgres import (
    test_complete_original_with_signed_quantifier_canonical_smoking_cold_replay as initial_turn,
)
from test_rental_task_lifecycle_v2_postgres import events_for
from test_source_purpose_claim_boundary_v8_postgres import agent  # noqa: F401
from test_task_purpose_v2_binding import proposal

from api.domain.rental_candidate_evidence import inspect_candidate
from api.domain.rental_decision import assess_candidate, assessment_input
from api.domain.search import SearchScreening
from api.persistence.models import RentalPreferenceTurn, RentalWorkflowToolRun
from api.services import conversation_tools
from api.services.conversation_context import load_conversation_context

FEES = '关于刚才这套，哪些是广告原文已经写明的，哪些还需要问屋主？如果出现清洁费、押金或水电费，请区分已写明的金额和通常需要询问的项目。这一轮只解释已有依据，不要帮我们联系任何人，也不要找新广告。'


@pytest.mark.parametrize('case', ['price', 'fees', 'overflow'])
@pytest.mark.parametrize('original_text', [False, True])
def test_canonical_single_source_answer_material_cold_and_no_new_work(agent, monkeypatch, case, original_text):  # noqa: F811
    fees, overflow = case != 'price', case == 'overflow'
    original_fixture = initial_module.fixture
    def source_fixture(**kwargs):
        # Explicit controlled source seeded BEFORE display, not a fabricated
        # derived privacy flag or mutated previous observation.
        quote = ('独享普通房。1人1200新币/月，2人1500新币/月。No smoking。'
            '电费另计，电费按实际用量计算。根据过往记录，正常使用约$30–$50/月。'
            '广告交通说法：步行5分钟到Bugis MRT。')
        tools, row, decision = original_fixture(quote=quote,
            offer_quote='2人1500新币/月', amount=1500, offer_party=2)
        facts = inspect_candidate(title=row.title, description=row.description,
            listing_type='room', metadata={})
        assert facts.privacy == 'private_room'
        return tools, row.model_copy(update={'advisor_evidence': facts}), decision
    monkeypatch.setattr(initial_module, 'fixture', source_fixture)
    initial_turn(agent, monkeypatch, '我们都不吸烟', 'pass')
    with agent.factory() as session:
        prior = session.scalar(select(RentalPreferenceTurn).where(RentalPreferenceTurn.task_id == agent.task))
        before = deepcopy(prior.response_payload)
        original_before = deepcopy(before)
        selected = before['advisor']['candidate_ids'][0]
    if fees:
        agent.actions.append({'task_context': proposal(QUOTE, 'source_inspection',
            listing_ids=[selected], original_text=True)})
        scoped = post(agent, MESSAGE, revision=before['preference_revision'], message_id=uuid4().hex)
        assert scoped.status_code == 200 and scoped.json()['advisor']['candidate_ids'] == [selected]
        before = scoped.json()
    message, quote = (FEES, FEES[7:63]) if fees else (MESSAGE, QUOTE)
    agent.actions.append({'task_context': proposal(quote, 'source_inspection',
        listing_ids=[selected], original_text=original_text)})
    search = conversation_tools.search_listings
    reads = []
    def only_selected(session, request, **kwargs):
        subset = kwargs.get('only_listing_ids')
        assert subset and tuple(map(str, subset)) == (selected,)
        reads.extend(map(str, subset))
        result = search(session, request, **kwargs)
        rows = tuple(r for r in result.listings if r.listing_id in subset)
        if overflow:
            # A newly read source version, not a rewritten historical reply.
            raw = '押金约定' + '甲' * 5000 + '，不退还。'
            rows = tuple(r.model_copy(update={'description': raw, 'observation_id': uuid4(),
                'advisor_evidence': inspect_candidate(title=r.title, description=raw,
                    listing_type='room', metadata={})}) for r in rows)
            context = kwargs['assessment_context'].model_copy(update={
                'criteria': request.criteria, 'requested_rental_mode': request.rental_mode,
                'catalog_revision': result.projection.catalog_revision})
            current = []
            for row in rows:
                decision = assess_candidate(assessment_input(row), context)
                current.append(row.model_copy(update={'candidate_assessment': decision,
                    'screening': SearchScreening(**decision.screening_result.model_dump())}))
            rows = tuple(current)
        return result.model_copy(update={'listings': rows, 'total': len(rows)})
    monkeypatch.setattr(conversation_tools, 'search_listings', only_selected)
    mid = uuid4().hex
    response = post(agent, message, revision=before['preference_revision'], message_id=mid)
    assert response.status_code == 200, response.text
    body = response.json()
    if directory := os.environ.get('SOURCE_QUESTION_EVIDENCE_DIR'):
        dest = Path(directory)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / (case + '-' + str(original_text) + '-response.private.json')).write_text(json.dumps(body, ensure_ascii=False, indent=2))
        (dest / (case + '-' + str(original_text) + '-events.private.json')).write_text(json.dumps([
            {'type': e.event_type, 'payload': e.payload} for e in events_for(agent, body)],
            ensure_ascii=False, indent=2, default=str))
    assert body['conversation_agent']['final_answer_valid'], body
    assert body['conversation_agent']['model_calls'] == 1
    assert body['conversation_agent']['tool_calls'] == 1 and reads == [selected]
    assert body['advisor']['candidate_ids'] == ([] if overflow else [selected])
    assert body['preference_state']['values'] == before['preference_state']['values']
    if overflow:
        assert '回复长度限制' in body['reply'] and '未完成' in body['reply']
        assert len(body['reply']) < 4000 and not (body.get('recommendation') or {}).get('preview')
    elif fees:
        assert '押金：本轮读到的广告文本未明确' in body['reply']
        assert '清洁费：本轮读到的广告文本未明确' in body['reply']
        assert '电费：广告文本已写' in body['reply']
        assert '30' in body['reply'] and '50' in body['reply']
        assert '不是固定总价' in body['reply'] and '通常待询问的项目' in body['reply']
    else:
        assert '双人档为两人合计' in body['reply']
        assert '不等于屋主已接受夫妻入住' in body['reply']
    with agent.factory() as session:
        rows = list(session.scalars(select(RentalWorkflowToolRun).where(
            RentalWorkflowToolRun.run_id == body['workflow_run_id'])))
        assert [r.tool_name for r in rows] == ['listings.detail']
        assert rows[0].parameters['listing_id'] == selected
        assert session.get(RentalPreferenceTurn, prior.id).response_payload == original_before
        cold = load_conversation_context(session, user_id=USER_ID, task_id=agent.task)
        assert cold.preferences.model_dump(mode='json') == body['preference_state']
    events = events_for(agent, body)
    completed = [e.payload['state']['completion'] for e in events
        if e.event_type == 'agent.rental_task_checkpoint' and e.payload['state'].get('completion')]
    assert completed and completed[-1][0]['status'] == ('partial' if overflow else 'delivered')
    if overflow:
        assert 'complete_requested_source_questions' in completed[-1][0]['missing']
    count = len(agent.calls), [e.id for e in events]
    replay = post(agent, message, revision=before['preference_revision'], message_id=mid)
    assert replay.status_code == 200 and replay.json()['replayed']
    assert replay.json()['reply'] == body['reply']
    assert count == (len(agent.calls), [e.id for e in events_for(agent, body)])
