"""Exact one-owned-source request and terminal route work retain honest partials."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_source_verification_closure import source_tools
from test_task_purpose_v2_binding import proposal

from api.domain.preference_identity import state_identity
from api.domain.rental_progressive import RentalWorkNode, bind_task_proposal_v2
from api.services.conversation_agent import validate_answer
from api.services.rental_completion import finalize_task_turn
from api.services.rental_owned_comparison import comparison_ids
from api.services.rental_source_verification import source_verification_projection
from api.services.rental_task_lifecycle import canonical_source_scope

ORIGINAL_F1_QUOTE = '请把本轮实际查到的房源放在一起比较：广告月租、卧室安排、单人入住及女生或国籍限制'


def one_source_scope(message=ORIGINAL_F1_QUOTE):
    tools, _ = source_tools()
    key = tools.search_result.listings[0].listing_id
    tools.message = message
    tools.task_state = tools.task_state.model_copy(update={'purpose': None})
    tools.historical_listing_ids = {key}
    tools.baseline_listing_ids = (key,)
    tools.source_consultation_refs = ({'listing_id': str(key), 'title': 'Actual shown source',
        'display_sequence': '1', 'latest_turn_sequence': '1', 'presentation_role': 'selected'},)
    return tools, key


def test_original_one_owned_ID_proposal_is_bound_not_invented_pair_or_discovery():
    tools, key = one_source_scope()
    purpose = bind_task_proposal_v2(proposal(ORIGINAL_F1_QUOTE, 'owned_comparison',
        listing_ids=[str(key)]), message=tools.message)
    scope = canonical_source_scope(tools, purpose)
    assert scope == {str(key)}
    owned = {k: getattr(tools.task_state, k) for k in ('owner_id','task_id','message_id','epoch')}
    accepted = tools.task_state.accept_purpose(purpose, message=tools.message,
        owned_ids=(str(key),), owned_context=owned, source_scope_ids=scope)
    assert accepted.purpose.goals[0].listing_ids == (str(key),)
    assert accepted.purpose.goals[0].kind == 'owned_comparison'
    # The legacy untyped path still has its original explicit-consent/pair fence.
    legacy = SimpleNamespace(**{k:getattr(tools,k) for k in ('message','historical_listing_ids',
        'baseline_listing_ids','source_consultation_refs','context_reset')})
    assert comparison_ids(legacy) == ()


@pytest.mark.parametrize('message',[
    '广告说：“'+ORIGINAL_F1_QUOTE+'”。', '假设'+ORIGINAL_F1_QUOTE+'。',
    '不要比较本轮实际查到的房源。', '请比较刚才第一套和第二套，不找新房，不查路线。',
    '请把没有提到的房源放在一起比较。',
])
def test_one_source_partial_does_not_authorize_quoted_hypothetical_foreign_or_missing_selector(message):
    tools, key = one_source_scope(message)
    with pytest.raises(ValueError):
        purpose = bind_task_proposal_v2(proposal(message, 'owned_comparison', listing_ids=[str(key)]), message=message)
        scope = canonical_source_scope(tools, purpose)
        owned = {k:getattr(tools.task_state,k) for k in ('owner_id','task_id','message_id','epoch')}
        tools.task_state.accept_purpose(purpose,message=message,owned_ids=(str(key),),
            owned_context=owned,source_scope_ids=scope)


def failed_route_tools():
    tools, _ = source_tools()
    tools.message = tools.message.replace('通勤时间先不计算。','')
    tools.user_reports = (tools.message,)
    from api.domain.rental_decision import decision_evidence
    decisions = {row.listing_id: decision_evidence(row,tools.state,reports=tools.user_reports,
        owner_id=tools.user_id,task_id=tools.task_id,catalog_revision='catalog-current')
        for row in tools.search_result.listings}
    tools.decision = lambda row: decisions[row.listing_id]
    for item in tools.observations['ads']['listings']:
        row = next(r for r in tools.search_result.listings if str(r.listing_id)==item['listing_id'])
        item['source_excerpt'] = row.description
    node = RentalWorkNode(node_id='route-attempt',tool='commute.compare',parameters_sha256='a'*64,
        status='succeeded',source_id='failed-route',tool_run_id=str(uuid4()))
    from api.services.rental_progressive_gate import current_plan
    tools.task_state = tools.task_state.model_copy(update={'nodes':(node,),
        'progressive':current_plan(tools)})
    row=tools.search_result.listings[0]
    tools.sources['failed-route']={'tool':'commute.compare','tool_run_id':node.tool_run_id}
    tools.observations['failed-route']={'tool':'commute.compare','status':'succeeded',
        'preference_identity':state_identity(tools.state),'catalog_revision':'catalog-current',
        'binding':{'task_id':str(tools.task_id)},'route_observations':[{
            'status':'unavailable','reason':'ROUTE.PROVIDER_AUTHENTICATION_FAILED',
            'listing':{'listing_id':str(row.listing_id),'observation_id':str(row.observation_id)}}]}
    tools.source_listing_ids['failed-route']={row.listing_id}
    return tools


def test_actual_terminal_route_failure_does_not_discard_qualified_source_facts_or_clear_routing():
    from api.domain.rental_route_work import route_work_policy
    tools=failed_route_tools()
    view=source_verification_projection(tools)
    assert view and view.mode=='route_incomplete' and len(view.answer.listing_ids)==2
    assert '认证失败' in view.answer.reply and '不是适合你的推荐' in view.answer.reply
    assert route_work_policy(tools).work_allowed and not route_work_policy(tools).deferred
    validate_answer(view.answer,tools)
    answer,_,completion=finalize_task_turn(tools)
    assert answer.listing_ids and completion['status']=='partial'
    assert not answer.travel_references and not answer.route_plans


@pytest.mark.parametrize('mutation',['no_attempt','reserved','foreign_task','stale_catalog','stale_observation','source_run_mismatch','no_failure'])
def test_route_partial_never_borrows_unexecuted_foreign_or_successful_route_authority(mutation):
    tools=failed_route_tools();obs=tools.observations['failed-route']
    if mutation=='no_attempt':tools.task_state=tools.task_state.model_copy(update={'nodes':()})
    elif mutation=='reserved':tools.task_state=tools.task_state.model_copy(update={'nodes':tuple(n.model_copy(update={'status':'reserved'})for n in tools.task_state.nodes)})
    elif mutation=='foreign_task':obs['binding']['task_id']='foreign'
    elif mutation=='stale_catalog':obs['catalog_revision']='old'
    elif mutation=='stale_observation':obs['route_observations'][0]['listing']['observation_id']='old'
    elif mutation=='source_run_mismatch':tools.sources['failed-route']['tool_run_id']='foreign'
    else:obs['route_observations'][0]['status']='succeeded'
    assert source_verification_projection(tools) is None


def test_bound_route_node_cannot_borrow_reason_from_an_unbound_observation():
    from copy import deepcopy

    from api.services.rental_source_verification import terminal_route_failure
    tools = failed_route_tools()
    tools.observations['unbound-route'] = deepcopy(tools.observations['failed-route'])
    tools.observations['failed-route']['catalog_revision'] = 'stale'
    assert terminal_route_failure(tools) is None
    assert source_verification_projection(tools) is None


def test_finalizer_retains_quoted_conflict_travel_and_utility_cost_without_claiming_routes_or_rent():
    # Semantic-equivalent public fixture for archived F2: complete source rule
    # paragraph also contains advertised walking time and utility cost range.
    # These are exact diagnostic quotations, not our route or rent assertions.
    from api.domain.rental_candidate_evidence import (
        CandidateEvidence,
        SourceTagEvidence,
    )
    from api.domain.rental_decision import decision_evidence
    from api.services.rental_source_quotation import source_quotation_spans
    tools = failed_route_tools()
    first, second = tools.search_result.listings
    paragraph = '租赁规定 • 禁止煮饭 • 电费 normal usage $30–$50/month • 步行5分钟到地铁'
    first = first.model_copy(update={'description': '普通房，单人980新币/月；' + paragraph + '。',
        'advisor_evidence': CandidateEvidence(source_tags=(SourceTagEvidence(quote='可煮',
            field='normalization_metadata.source_details.tags.0'),))})
    tools.search_result = tools.search_result.model_copy(update={'listings': (first, second)})
    for item in tools.observations['ads']['listings']:
        row = first if item['listing_id'] == str(first.listing_id) else second
        item['source_excerpt'] = row.description
    decisions = {row.listing_id: decision_evidence(row, tools.state, reports=tools.user_reports,
        owner_id=tools.user_id, task_id=tools.task_id, catalog_revision='catalog-current')
        for row in (first, second)}
    assert all(d.eligibility == 'eligible' for d in decisions.values())
    tools.decision = lambda row: decisions[row.listing_id]
    answer, _, completion = finalize_task_turn(tools)
    assert completion['status'] == 'partial' and completion['delivery_rejection'] is None
    assert len(answer.listing_ids) == 2 and '认证失败' in answer.reply
    assert paragraph in answer.reply and '$30–$50/month' in answer.reply
    assert any(paragraph in quote for _, _, quote in source_quotation_spans(answer, tools))
    assert not answer.travel_references and not answer.route_plans
    # Exact renderer recognition is not permission for arbitrary extra amounts
    # or model-authored travel claims outside its attested complete payload.
    for suffix in ('这间广告月租S$50。', '步行3分钟就能到学校。'):
        with pytest.raises(ValueError):
            validate_answer(answer.model_copy(update={'reply': answer.reply + suffix}), tools)


def test_actual_C8_omitted_IDs_and_explanation_use_only_same_disclosed_scope():
    from copy import deepcopy

    from api.services.rental_task_lifecycle import reconcile_goal_scope
    message = ORIGINAL_F1_QUOTE + '，分别哪些有证据、哪些没写清楚？给出各房源来源和取舍理由，不要把待核实说成符合。'
    tools, key = one_source_scope(message)
    raw = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison')
    raw['goals'].append({'kind': 'explanation', 'actor': 'current_user',
        'quote': '给出各房源来源和取舍理由', 'modality': 'request'})
    original = deepcopy(raw)
    bound = bind_task_proposal_v2(raw, message=message)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert raw == original and not any(g.listing_ids for g in bound.goals)
    assert scope == {str(key)}
    assert all(g.listing_ids == (str(key),) for g in accepted.goals)
    owned = {k: getattr(tools.task_state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}
    assert tools.task_state.accept_purpose(accepted, message=message, owned_ids=(str(key),),
        owned_context=owned, source_scope_ids=scope).purpose == accepted


@pytest.mark.parametrize('mutation', ['wrong_ID', 'extra_ID', 'hidden', 'missing_ordinal',
    'legacy', 'standalone_explanation', 'future_display', 'ambiguous'])
def test_omitted_ID_normalization_does_not_repair_wrong_or_undisclosed_scope(mutation):
    from api.services.rental_task_lifecycle import bind_disclosed_source_scope
    tools, key = one_source_scope()
    quote = ORIGINAL_F1_QUOTE
    extras = {}
    if mutation == 'wrong_ID': extras['listing_ids'] = [str(uuid4())]
    elif mutation == 'extra_ID': extras['listing_ids'] = [str(key), str(uuid4())]
    elif mutation == 'hidden': quote = '请比较没有提到的房源'
    elif mutation == 'missing_ordinal': quote = '请比较刚才第一套和第二套，不找新房，不查路线'
    elif mutation == 'ambiguous': quote = '请比较可能推荐过的房源'
    elif mutation == 'future_display':
        tools.source_consultation_refs = tuple({**r, 'display_sequence': '3', 'latest_turn_sequence': '2'} for r in tools.source_consultation_refs)
    tools.message = quote
    kind = 'explanation' if mutation == 'standalone_explanation' else 'owned_comparison'
    if mutation == 'legacy': tools.task_protocol = 'rental-task-context-v1'
    raw = proposal(quote, kind, **extras)
    bound = bind_task_proposal_v2(raw, message=quote)
    normalized = bind_disclosed_source_scope(tools, bound)
    assert normalized.goals[0].listing_ids == bound.goals[0].listing_ids


@pytest.mark.parametrize('explicit_ids', [False, True])
@pytest.mark.parametrize('message,quote', [('广告说：“'+ORIGINAL_F1_QUOTE+'”。', ORIGINAL_F1_QUOTE),
    ('假设'+ORIGINAL_F1_QUOTE+'。', ORIGINAL_F1_QUOTE),
    ('不要比较本轮实际查到的房源。', '比较本轮实际查到的房源'),
    ('不要'+ORIGINAL_F1_QUOTE, ORIGINAL_F1_QUOTE)])
def test_source_IDs_cannot_shed_original_current_occurrence_guard(message, quote, explicit_ids):
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    tools, key = one_source_scope(message)
    with pytest.raises(ValueError):
        bound = bind_task_proposal_v2(proposal(quote, 'owned_comparison',
            **({'listing_ids': [str(key)]} if explicit_ids else {})), message=message)
        purpose, scope = reconcile_goal_scope(tools, bound)
        owned = {k: getattr(tools.task_state, k) for k in ('owner_id', 'task_id', 'message_id', 'epoch')}
        tools.task_state.accept_purpose(purpose, message=message, owned_ids=(str(key),),
            owned_context=owned, source_scope_ids=scope)


def test_omitted_inspection_ID_is_current_selector_not_a_new_discovery_goal():
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    tools, key = one_source_scope('只读刚才第一套广告原文')
    bound = bind_task_proposal_v2(proposal(tools.message, 'source_inspection', original_text=True), message=tools.message)
    accepted, scope = reconcile_goal_scope(tools, bound)
    assert accepted.goals[0].listing_ids == (str(key),) and scope == {str(key)}
    assert accepted.goals[0].kind == 'source_inspection' and accepted.goals[0].original_text


def test_explanation_missing_ID_needs_its_own_same_sibling_scope():
    from api.services.rental_task_lifecycle import bind_disclosed_source_scope
    message = ORIGINAL_F1_QUOTE + '。请解释没有提到的房源。'
    tools, _ = one_source_scope(message)
    raw = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison')
    raw['goals'].append({'kind': 'explanation', 'actor': 'current_user',
        'quote': '请解释没有提到的房源', 'modality': 'request'})
    normalized = bind_disclosed_source_scope(tools, bind_task_proposal_v2(raw, message=message))
    assert normalized.goals[0].listing_ids and not normalized.goals[1].listing_ids


@pytest.mark.parametrize('explicit_ids', [False, True])
def test_repeated_source_quote_cannot_borrow_prior_positive_act_for_denied_occurrence(explicit_ids):
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    message = ORIGINAL_F1_QUOTE + '。不要' + ORIGINAL_F1_QUOTE
    tools, key = one_source_scope(message)
    raw = proposal(ORIGINAL_F1_QUOTE, 'owned_comparison', occurrence=1,
        **({'listing_ids': [str(key)]} if explicit_ids else {}))
    bound = bind_task_proposal_v2(raw, message=message)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)


def test_generic_source_request_retains_proved_display_after_source_free_reply():
    from api.services.rental_task_lifecycle import bind_disclosed_source_scope
    tools, key = one_source_scope()
    tools.source_consultation_refs = tuple({**r, 'latest_turn_sequence': '2'}
        for r in tools.source_consultation_refs)
    bound = bind_task_proposal_v2(proposal(ORIGINAL_F1_QUOTE, 'owned_comparison'), message=tools.message)
    assert bind_disclosed_source_scope(tools, bound).goals[0].listing_ids == (str(key),)


def test_explicit_latest_reply_does_not_borrow_an_older_proved_source_display():
    from api.services.rental_task_lifecycle import reconcile_goal_scope
    tools, _ = one_source_scope('请核对上一条回复第一条广告有没有明确写最多住几个人？')
    tools.source_consultation_refs = tuple({**r, 'latest_turn_sequence': '2'}
        for r in tools.source_consultation_refs)
    bound = bind_task_proposal_v2(proposal(tools.message, 'source_inspection'), message=tools.message)
    with pytest.raises(ValueError, match='SOURCE_SCOPE_NOT_BOUND'):
        reconcile_goal_scope(tools, bound)
