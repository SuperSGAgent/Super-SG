from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_rental_price_validation import check, fixture

from api.domain.conversation_agent import FinalAnswer
from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_source_browse import is_canonical_source_browse, source_browse


def browse_fixture():
    tools, rows = fixture([('义顺846店屋', '小房600/月；普通房单人900。'),
                           ('Braddell View', '小房980/月；普通房1180。')])
    tools.message = '人数预算未定，我现在只想浏览现有广告例子，不当作适合我的推荐。'
    tools.search_result.projection = SimpleNamespace(catalog_revision='current')
    tools.search_is_partial = False
    tools.source_listing_ids = {'ads': set(tools.observed_listing_ids)}
    tools.sources = {'ads': {'tool': 'listings.search'}}
    tools.task_id = uuid4()
    tools.observations = {'ads': {'tool': 'listings.search', 'status': 'succeeded',
        'catalog_revision': 'current', 'listings': [{'listing_id': str(row.listing_id),
        'observation_id': str(row.observation_id)} for row in rows]}}
    return tools, rows


def test_failed_monthly_authoring_recovers_verbatim_source_browse_without_new_calls():
    tools, rows = browse_fixture()
    with pytest.raises(ValueError, match='MONTHLY_PRICE_NOT_SOURCE_GROUNDED'):
        check('1. 义顺846店屋普通房单人900/月。\n2. Braddell View普通房1180/月。', tools, rows)
    answer = source_browse(tools, listing_ids=tuple(row.listing_id for row in rows))
    bound = bind_execution_evidence(answer, tools)
    validate_answer(bound, tools)
    assert bound == answer and is_canonical_source_browse(bound, tools)
    assert '普通房单人900。' in bound.reply and '900/月' not in bound.reply
    assert '不是适合你的推荐' in bound.reply
    assert not bound.route_plans and not bound.travel_references


@pytest.mark.parametrize('change', ['stale', 'foreign', 'paused', 'hypothetical', 'unseen',
                                  'no_observation', 'no_catalog', 'partial', 'personalized', 'consult',
                                  'no_search_observation', 'catalog_mismatch', 'foreign_task', 'old_observation'])
def test_browse_recovery_fail_closed(change):
    tools, rows = browse_fixture()
    ids = tuple(row.listing_id for row in rows)
    if change == 'stale': tools.search_identity = 'old'
    elif change == 'foreign': tools.source_listing_ids.clear()
    elif change == 'paused': tools.context = SimpleNamespace(search_paused=True)
    elif change == 'hypothetical': tools.message = '假设我只想浏览现有广告例子'
    elif change == 'unseen': tools.observed_listing_ids.clear()
    elif change == 'no_observation': rows[0].observation_id = None
    elif change == 'no_catalog': tools.search_result.projection = None
    elif change == 'partial': tools.search_is_partial = True
    elif change == 'personalized': tools.message = '请推荐适合我的房源'
    elif change == 'no_search_observation': tools.observations.clear()
    elif change == 'catalog_mismatch': tools.observations['ads']['catalog_revision'] = 'old'
    elif change == 'foreign_task': tools.observations['ads']['binding'] = {'task_id': str(uuid4())}
    elif change == 'old_observation': tools.observations['ads']['listings'][0]['observation_id'] = str(uuid4())
    else: tools.message = '只核对上一轮广告原文，先浏览现有广告'
    assert source_browse(tools, listing_ids=ids) is None


def test_edited_quote_or_cross_listing_cannot_use_canonical_price_exception():
    tools, rows = browse_fixture()
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    assert answer.listing_ids == (rows[0].listing_id,)
    for changed in [answer.model_copy(update={'reply': answer.reply.replace('单人900。', '单人900/月。')}),
                    answer.model_copy(update={'listing_ids': (rows[1].listing_id,)}),
                    answer.model_copy(update={'listing_ids': (uuid4(),)})]:
        assert not is_canonical_source_browse(changed, tools)
        with pytest.raises(ValueError):
            validate_answer(bind_execution_evidence(changed, tools), tools)


def test_canonical_quotation_can_report_source_text_not_parser_interpretation():
    tools, rows = browse_fixture()
    rows[0].description = '普通房1200/月（两个人住）。广告口径以原文为准。'
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    validate_answer(bind_execution_evidence(answer, tools), tools)
    assert all(clause in answer.reply for clause in rows[0].description.split("。") if clause)


def test_mixed_travel_and_price_clause_is_excluded_not_rewritten_as_a_quote():
    tools, rows = browse_fixture()
    rows[0].description = '小房600/月，普通房900步行3分钟到地铁；单人入住。'
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    assert '小房600/月' in answer.reply
    assert '普通房900' not in answer.reply and '3分钟' not in answer.reply
    validate_answer(bind_execution_evidence(answer, tools), tools)


@pytest.mark.parametrize('unit', ['秒', 'seconds', 'sec', '分钟', 'hours'])
def test_known_travel_time_units_are_omitted_including_mixed_price_clause(unit):
    tools, rows = browse_fixture()
    rows[0].description = f'普通房900步行13{unit}到站；小房600/月。'
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    assert f'13{unit}' not in answer.reply and '普通房900' not in answer.reply
    assert '小房600/月。' in answer.reply
    validate_answer(bind_execution_evidence(answer, tools), tools)


def test_oversized_source_clause_is_skipped_whole_not_cutting_off_restriction():
    tools, rows = browse_fixture()
    rows[0].description = '普通房1200/月' + '甲' * 700 + '仅限夫妻；小房600/月。'
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    assert '1200' not in answer.reply and '仅限夫妻' not in answer.reply
    assert '小房600/月。' in answer.reply


def test_source_excerpt_never_splits_a_thousands_separator_into_a_new_price():
    tools, rows = browse_fixture()
    rows[0].description = '普通房S$1,200/月，单人住；主人房S$1,800/月。'
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    assert 'S$1,200/月' in answer.reply and 'S$1,800/月' in answer.reply
    assert '1,\n200/月' not in answer.reply
    validate_answer(bind_execution_evidence(answer, tools), tools)


def test_exact_canonical_finalanswer_and_agentstep_share_only_same_field_proof():
    tools, rows = browse_fixture()
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    final = FinalAnswer.model_validate(answer.model_dump(exclude={'action', 'calls'}))
    assert is_canonical_source_browse(final, tools)
    assert not is_canonical_source_browse(final.model_copy(update={'reply': final.reply + '900/月'}), tools)
