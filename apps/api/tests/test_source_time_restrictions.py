"""Original use restrictions are not invented provider travel measurements."""
import pytest
from test_rental_source_browse import browse_fixture
from test_rental_source_consultation import add_read, source_fixture

from api.services.conversation_agent import bind_execution_evidence, validate_answer
from api.services.rental_source_browse import _excerpt, source_browse
from api.services.rental_source_consultation import (
    original_quotation_spans,
    source_consultation_quote,
)


@pytest.mark.parametrize('source,required', [
    ('冷气(晚上睡觉开8小时)，不能煮饭。', ('开8小时', '不能煮饭')),
    ('Aircon night time 8hrs on timer. No visitors.', ('8hrs on timer', 'No visitors')),
    ('空调每天8小时，广告称步行5分钟到地铁。', ('空调每天8小时',)),
    ('允许小煮，每次不超过30分钟。', ('不超过30分钟',)),
    ('Ad says 10 minutes to MRT; aircon8hours/day.', ('aircon8hours/day',)),
])
def test_nontravel_duration_restrictions_survive_browse_and_original_read(source, required):
    tools, rows = browse_fixture()
    rows[0].description = source
    answer = source_browse(tools, listing_ids=(rows[0].listing_id,))
    validate_answer(bind_execution_evidence(answer, tools), tools)
    assert all(text in answer.reply for text in required)
    assert not answer.travel_references and not answer.route_plans
    tools, rows = source_fixture()
    tools.message = '暂停，只核对已展示第一套的广告原文。'
    rows[0].description = source
    add_read(tools, rows[0])
    answer = source_consultation_quote(tools)
    validate_answer(bind_execution_evidence(answer, tools, search_paused=True), tools)
    assert all(text in answer.reply for text in required)
    assert not answer.travel_references and not answer.route_plans


def original():
    tools, rows = source_fixture()
    tools.message = '暂停，只核对已展示第一套广告原文。'
    rows[0].description = '冷气夜间8小时；只限一人住。'
    add_read(tools, rows[0])
    return tools, rows, source_consultation_quote(tools)


def test_original_mode_cannot_invent_an_appliance_time_limit():
    tools, _, answer = original()
    forged = answer.model_copy(update={'reply': answer.reply.replace('夜间8小时', '夜间24小时')})
    with pytest.raises(ValueError, match='SOURCE_ORIGINAL_NOT_VERBATIM'):
        validate_answer(forged, tools)


def test_original_mode_never_credits_an_added_unmeasured_travel_assertion():
    tools, _, answer = original()
    forged = answer.model_copy(update={'reply': answer.reply + '\n我已核实通勤8分钟。'})
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_answer(forged, tools)


def test_foreign_observation_does_not_gain_original_read_authority():
    tools, rows, _ = original()
    for value in tools.observations.values():
        value['binding']['task_id'] = 'foreign-task'
    assert source_consultation_quote(tools) is None
    assert rows[0].description == '冷气夜间8小时；只限一人住。'


def test_source_duration_filter_keeps_price_and_original_nontravel_rules():
    text = '租金S$1,200/月；空调8小时；步行3分钟到地铁；不许访客。'
    result = _excerpt(text, 700)
    assert 'S$1,200/月' in result and '空调8小时' in result and '不许访客' in result
    assert '步行3分钟' not in result


def test_original_read_preserves_mixed_price_and_advertised_travel_as_unmeasured_quote():
    tools, rows, _ = original()
    rows[0].description = '普通房900步行3分钟到地铁；空调每天8小时。'
    answer = source_consultation_quote(tools)
    assert '普通房900步行3分钟到地铁' in answer.reply
    assert '空调每天8小时' in answer.reply
    assert '未经通勤测量' in answer.reply
    assert not answer.travel_references and not answer.route_plans
    validate_answer(answer, tools)
    forged = answer.model_copy(update={'reply': answer.reply.replace('步行3分钟', '步行4分钟')})
    assert not original_quotation_spans(forged, tools)
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_answer(forged, tools)


def test_repeated_originals_have_distinct_exact_quotation_spans():
    tools, rows = source_fixture()
    # This test exercises per-occurrence proof, not ambiguous range deixis.
    tools.message = '暂停，核对第一套、第二套广告原文。'
    for row in rows[:2]:
        row.description = '广告写步行5分钟到地铁；空调8小时。'
        add_read(tools, row)
    answer = source_consultation_quote(tools)
    spans = original_quotation_spans(answer, tools)
    assert len(spans) == 2 and spans[0][1] < spans[1][0]
    for start, end, text in spans:
        assert answer.reply[start:end] == text and '步行5分钟' in text
    validate_answer(answer, tools)


def test_source_attestation_never_covers_an_appended_unresolved_receipt():
    from api.domain.conversation_agent import AgentStep
    tools, _, _ = original()
    tools.unresolved_update_receipt = AgentStep(action='answer', reply='我已核实通勤8分钟。')
    answer = source_consultation_quote(tools)
    assert original_quotation_spans(answer, tools)
    assert all('我已核实' not in text for _, _, text in original_quotation_spans(answer, tools))
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_answer(answer, tools)


def test_an_advertisement_quote_cannot_be_promoted_to_provider_measurement():
    from api.commute.answer_contracts import TravelReference
    tools, rows, _ = original()
    rows[0].description = '广告写步行3分钟到地铁；空调8小时。'
    answer = source_consultation_quote(tools)
    forged = answer.model_copy(update={'travel_references': (TravelReference(
        text='步行3分钟', kind='verified_measurement', minutes=3,
        source=answer.citations[0]),)})
    with pytest.raises(ValueError, match='UNSUPPORTED_TRAVEL_MEASUREMENT'):
        validate_answer(forged, tools)


def test_generic_quote_span_must_match_the_exact_reply_occurrence():
    from api.commute.answer_validation import validate_travel_answer
    tools, _, answer = original()
    with pytest.raises(ValueError, match='SOURCE_QUOTATION_NOT_EXACT_SPAN'):
        validate_travel_answer(answer, tools, identity=tools.search_identity,
            source_quote_spans=((0, 3, 'different text'),))


@pytest.mark.parametrize('message', [
    '不要给我原文，只总结已展示广告的价格。',
    "Don't show me the original text; just summarize the prices.",
    '广告说“给我原文”，并不是我要求。',
    '假设我要求读取原文，会怎样？',
])
def test_original_mode_requires_owned_affirmative_text_request(message):
    from types import SimpleNamespace

    from api.services.rental_source_consultation import original_text_requested
    assert not original_text_requested(SimpleNamespace(message=message))
