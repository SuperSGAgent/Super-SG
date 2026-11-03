"""A single supplied street/postal entity must survive lexical clause splitting."""
import json
from pathlib import Path

import pytest
from test_pending_metadata_dispatch import pending

from api.domain.conversation_agent import UpdatePreferences, source_clauses
from api.domain.literal_destination_address import complete_literal_destination_evidence

ORIGINAL = json.loads((Path(__file__).parent / 'fixtures' /
    'original_C35_F2_literal_address_failure.json').read_text())
ADDRESS = '7 Jurong West Street 41，邮编649414'


def test_original_full_literal_is_accepted_by_strict_writer_with_complete_source_quote():
    tools, _ = pending()
    assert tools.message == ORIGINAL['turns'][1]['message'] and ADDRESS in tools.message
    action = UpdatePreferences(tool='preferences.propose', operations=[{
        'f': 'destination.school', 'v': ADDRESS, 's': 'hard', 'q': '地址是 ' + ADDRESS}])
    patch, _, _, transition, _ = tools.prepare_preference_change(action)
    assert patch.operations[0].value == ADDRESS
    assert any(v.field == 'destination.school' and v.value == ADDRESS for v in transition.state.values)
    assert tools.state == tools.original  # Preflight is not a write.


def test_original_selected_address_clause_retains_the_same_atomic_postal_literal():
    tools, step = pending()
    assert tools.message == ORIGINAL['turns'][1]['message']
    assert ADDRESS in tools.message and step.original_typed_base.changes.school == ADDRESS
    assert not step.need_resolution.rejected_targets
    action = step.need_resolution.accepted_action
    operations = action.patch(tools.original.revision, tools.message_id, tools.message).operations
    value = next(op for op in operations if op.field == 'destination.school')
    assert value.value == ADDRESS and value.evidence_text == '地址是 ' + ADDRESS
    assert value.evidence_text in tools.message
    assert tools.state == tools.original


def address_quote(message, *, index=1, value=ADDRESS):
    cursor = 0
    spans = []
    for clause in source_clauses(message):
        start = message.index(clause, cursor)
        spans.append((start, start + len(clause)))
        cursor = start + len(clause)
    return complete_literal_destination_evidence(message, value, spans[index])


@pytest.mark.parametrize('index', [0, 2, 3])
def test_other_clause_or_postal_tail_cannot_borrow_the_address_start(index):
    assert address_quote(ORIGINAL['turns'][1]['message'], index=index) is None


@pytest.mark.parametrize('prefix', ['假设', '以前', '房东说：', '朋友说：', '“'])
def test_complete_address_does_not_clip_noncurrent_or_foreign_ownership(prefix):
    assert address_quote(prefix + ORIGINAL['turns'][1]['message']) is None


@pytest.mark.parametrize('change', [
    lambda s: s.replace('邮编649414', '邮编649414或649415'),
    lambda s: s.replace('，邮编649414', '。邮编649414'),
    lambda s: s.replace('，邮编649414', '，朋友说邮编649414'),
    lambda s: s.replace('地址是 ', '地址不是 '),
    lambda s: s.replace('地址是 ', '不要使用地址是 '),
    lambda s: s.split('。')[0] + '。那是我朋友的地址。',
    lambda s: s.split('。')[0] + '。这是旧地址。',
    lambda s: s + '上述情况只是一个假设。',
])
def test_alternate_split_attributed_denied_or_retracted_address_does_not_extend(change):
    assert address_quote(change(ORIGINAL['turns'][1]['message'])) is None


@pytest.mark.parametrize('value', [ADDRESS.replace('41', '42'),
    ADDRESS.replace('649414', '649415'), 'Singapore ' + ADDRESS,
    ADDRESS.replace('，邮编', ', Singapore ')])
def test_no_value_normalization_or_provider_expansion(value):
    assert address_quote(ORIGINAL['turns'][1]['message'], value=value) is None


@pytest.mark.parametrize('lead', ['我不确认是 Lakeside 校区', '不要我确认是 Lakeside 校区'])
def test_independent_positive_raw_address_is_not_a_claim_of_confirmed_campus(lead):
    # These diagnostic cases initially copied the stronger accepted-campus
    # relation oracle. A raw address value is not a proved campus relation.
    # The existing current_destination_address relation negatives stay intact.
    message = ORIGINAL['turns'][1]['message'].replace('我确认是 Lakeside 校区', lead)
    assert address_quote(message) == '地址是 ' + ADDRESS
