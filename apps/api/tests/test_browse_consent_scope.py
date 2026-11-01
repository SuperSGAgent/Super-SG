"""Frozen first-submit browse request and independent authorization contrasts."""
import pytest

from api.domain.rental_readiness import explicit_ad_browsing


@pytest.mark.parametrize('message', [
    '先不确定几个人，我明确只是浏览广告例子，不是在要适合我的推荐。',
    '先看看广告，不要修改预算。',
    '我不想现在确定人数，先浏览广告。',
    "Just browse advertisements, don't change my requirements.",
    '这不是个性化推荐，先浏览现有广告。',
])
def test_current_browse_consent_is_not_cancelled_by_unrelated_negation(message):
    assert explicit_ad_browsing(message)


@pytest.mark.parametrize('message', [
    '不要浏览广告，我要合适的房源。',
    '不要只给广告，我要合适的房源。',
    '我不是说先浏览广告。',
    '如果我说先看看广告，你会怎么做？',
    '假如我说，先浏览广告，你会做什么？',
    '先看看广告，但是不要浏览广告了。',
    "Don't just browse advertisements; recommend suitable homes.",
    '我有1500预算，帮我找适合的。',
])
def test_negated_hypothetical_and_suitability_requests_are_not_browse_authorization(message):
    assert not explicit_ad_browsing(message)


def test_current_request_before_a_later_conditional_is_still_current():
    assert explicit_ad_browsing('先浏览广告，如果合适我以后再确定人数。')


@pytest.mark.parametrize('message', ['‘先浏览广告’是什么意思？', '“先浏览广告”是什么意思？', '先浏览广告是什么意思？'])
def test_quoted_or_factual_browsing_phrase_is_not_an_action(message):
    assert not explicit_ad_browsing(message)


def test_owned_original_source_read_is_not_new_search_or_resume():
    from api.domain.rental_followthrough import (
        rental_search_control,
        source_consultation_requested,
    )
    request = '只查上一轮显示的广告限制和价格原文；不要新找、不要算路。'
    assert source_consultation_requested(request)
    assert rental_search_control(request) != 'resume'


@pytest.mark.parametrize('message', ['不要查上一轮广告原文。', '假设我说查上一轮广告原文，你会怎样？'])
def test_negated_and_hypothetical_source_reads_are_not_allowed(message):
    from api.domain.rental_followthrough import source_consultation_requested
    assert not source_consultation_requested(message)


@pytest.mark.parametrize('message', ["'just browse' is an example, not my request.", 'What happens when someone says just browse advertisements?'])
def test_english_quoted_and_reported_factual_examples_grant_no_browsing(message):
    assert not explicit_ad_browsing(message)


@pytest.mark.parametrize('message', ['不想查上一轮广告原文。', '无需查上一轮广告原文。', '无须查上一轮广告原文。'])
def test_denied_original_source_read_does_not_authorize_execution(message):
    from api.domain.rental_followthrough import source_consultation_requested
    assert not source_consultation_requested(message)


@pytest.mark.parametrize('message', [
    '还没决定预算与人数，请先给我看几条现有广告，按广告分别列房型和原文报价，不要当作匹配。',
    '给我看几条广告示例，不用判断适不适合我。',
    '先展示广告，别判断是否适合我。',
    'Show me current ads; do not judge whether suitable for me.',
    '先展示广告，不要求符合我的需求。',
    '请展示一些已有广告的原文报价。',
    '列出两条当前租房广告，不要改我的条件。',
    '请提供三则现有广告原文。',
    'Show me a few existing rental advertisements, not personal matches.',
    'Please list some current ads as source examples.',
    'Display several advertisements; do not change my requirements.',
])
def test_direct_action_and_source_object_authorize_examples_without_browse_keyword(message):
    assert explicit_ad_browsing(message)


@pytest.mark.parametrize('message', [
    '我想在NUS附近合租。',
    '请推荐适合我的房子。',
    '请给我看几条适合我们两人的现有广告。',
    'Show me suitable homes near NUS.',
    'Show me advertisements suitable for me.',
    'Show me current ads that match my needs.',
    'Show me advertisements suitable for my family.',
    'Please show me ads matching our requirements.',
    '给我看几条现有广告，要适合我的需求。',
    '先展示广告，但必须符合我的要求。',
    '不要给我看几条现有广告，我要匹配。',
    '不用展示一些已有广告。',
    '不看广告。',
    '我不展示已有广告。',
    '并非给我看几条广告。',
    '不允许给我看几条广告。',
    '勿展示广告。',
    '无需提供三则广告原文。',
    '如果预算未定，给我看几条现有广告会怎样？',
    '假设我说，列出几条现有广告，你会如何执行？',
    '以后给我看几条现有广告，现在不要查。',
    '“给我看几条现有广告”是什么意思？',
    '『给我看几条现有广告』是什么意思？',
    '朋友说给我看几条现有广告。',
    '有人提到展示一些已有广告。',
    '给我看几条现有广告是什么意思？',
    '给我看几条现有广告不是我的请求。',
    "Don't show me existing ads.",
    'What does show me some current ads mean?',
    'Someone said show me a few current advertisements.',
    'If I said show me some ads, what would happen?',
])
def test_source_object_mention_is_not_current_nonpersonal_authorization(message):
    assert not explicit_ad_browsing(message)


def test_retained_final9_exact_native_search_proposal_passes_same_intake_admission_gate():
    from api.domain.conversation_agent import AgentStep, SearchHomes
    from api.domain.preferences import PreferenceState
    from api.domain.rental_readiness import rental_readiness

    message = '还没决定预算与人数，请先给我看几条现有广告，按广告分别列房型和原文报价，不要当作匹配。'
    proposal = AgentStep.model_validate({
        'action': 'tools', 'calls': [{'tool': 'listings.search', 'offset': 0}],
        'reply': '', 'intent': 'advise', 'listing_ids': [], 'citations': [],
        'travel_references': [], 'itinerary_references': [], 'route_plans': [],
    })
    assert isinstance(proposal.calls[0], SearchHomes)
    policy = rental_readiness(PreferenceState(), message)
    assert not policy.ready and len(policy.missing_fields) == 2
    # Exact admission predicate used before backend SearchHomes execution:
    assert not (not policy.ready and not policy.explicit_browsing)
    for request in ['我想在NUS附近合租。', '预算还没定，请推荐适合我的房间。',
                    '如果给我看几条现有广告，你会如何做？']:
        counterfactual = rental_readiness(PreferenceState(), request)
        assert not counterfactual.ready and not counterfactual.explicit_browsing


@pytest.mark.parametrize("message", [
    "先列几条当前广告作例子，按各自原文说房型和报价。我尚未确定预算和人数，不要判断是否适合我。",
    "请列三则已有广告的报价和房型，只展示原文。",
    "先列出两条租房广告作为例子，不要判断是否适合我。",
    "罗列一些当前广告原文，不改条件。",
    "列举两条现有广告的原文报价，不用判断是否符合我的要求。",
    "請列幾條現有廣告原文，不用判斷是否適合我。",
    "請羅列三則廣告。",
])
def test_source_listing_verbs_accept_optional_result_complements(message):
    assert explicit_ad_browsing(message)


@pytest.mark.parametrize("message", [
    "请列几条适合我的广告。",
    "先列几条当前广告，但必须匹配我们的需求。",
    "不要列当前广告。",
    "不想列几条当前广告。",
    "如果我说先列几条当前广告，你会如何做？",
    "假设预算未定，罗列一些广告意味着什么？",
    "朋友说先列几条当前广告。",
    "‘先列几条当前广告’是什么意思？",
    "先列几条当前广告不是我的请求。",
    "请列举适合我们两个人的房源。",
])
def test_source_listing_verb_variants_keep_authorization_boundaries(message):
    assert not explicit_ad_browsing(message)


def test_retained_system13_source_listing_is_not_a_personal_match_request():
    from api.domain.preferences import PreferenceState
    from api.domain.rental_readiness import rental_readiness

    policy = rental_readiness(PreferenceState(),
        "先列几条当前广告作例子，按各自原文说房型和报价。我尚未确定预算和人数，不要判断是否适合我。")
    assert not policy.ready
    assert len(policy.missing_fields) == 2
    assert policy.explicit_browsing


@pytest.mark.parametrize('determiner', ['现有', '现有的', '当前', '当前的', '现在的', '目前的', '已有的'])
def test_current_source_examples_use_deictic_determiner_not_complete_phrase_whitelist(determiner):
    from api.domain.rental_readiness import explicit_ad_browsing
    assert explicit_ad_browsing(f'列几条{determiner}租房广告例子，按原文说报价，不判断是否适合我。')
    assert not explicit_ad_browsing(f'如果我要列几条{determiner}租房广告例子会怎样？')
    assert not explicit_ad_browsing(f'列几条{determiner}租房广告例子，必须适合我。')
