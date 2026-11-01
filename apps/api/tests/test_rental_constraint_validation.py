from types import SimpleNamespace

import pytest
from test_rental_price_validation import check, fixture


@pytest.mark.parametrize('claim', ['仅可小煮', '只能小煮', '只可小煮', 'light cooking only', 'only light cooking'])
def test_light_permission_does_not_prove_a_maximum(claim):
    tools, rows = fixture([('Queenstown House', '普通房，可小煮，单人1200/月。')])
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check(f'Queenstown House普通房{claim}。', tools, rows)
    check('Queenstown House普通房广告写可小煮，正常做饭待确认。', tools, rows)


@pytest.mark.parametrize('source', ['普通房仅可小煮。', '普通房只能小煮。',
    '普通房可小煮，不可炒菜。', '普通房light cooking only.'])
def test_explicit_limit_or_permission_plus_normal_cooking_prohibition_supports_maximum(source):
    tools, rows = fixture([('Queenstown House', source)])
    check('Queenstown House普通房仅可小煮。', tools, rows)


def test_explicit_source_tag_can_support_limit_not_a_generic_permission_tag():
    tools, rows = fixture([('Queenstown House', '普通房出租。')])
    rows[0].advisor_evidence = SimpleNamespace(source_tags=(SimpleNamespace(quote='只能小煮'),))
    check('Queenstown House普通房仅可小煮。', tools, rows)
    rows[0].advisor_evidence.source_tags = (SimpleNamespace(quote='可小煮'),)
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check('Queenstown House普通房仅可小煮。', tools, rows)


def test_limit_cannot_be_borrowed_from_other_listing_or_room_variant():
    tools, rows = fixture([('Alpha House', '普通房可小煮。'), ('Beta House', '普通房只能小煮。')])
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check('1. Alpha House\n   - 普通房仅可小煮。\n2. Beta House', tools, rows)
    tools, rows = fixture([('Alpha House', '普通房可小煮；主人房只能小煮。')])
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check('Alpha House普通房仅可小煮。', tools, rows)


def test_negated_limit_not_reinstated_and_unrelated_negation_not_an_escape():
    tools, rows = fixture([('Alpha House', '普通房不再仅可小煮。')])
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check('Alpha House普通房仅可小煮。', tools, rows)
    check('Alpha House普通房不是仅可小煮，政策待确认。', tools, rows)
    with pytest.raises(ValueError, match='COOKING_LIMIT_NOT_SOURCE_GROUNDED'):
        check('不再找贵房源，Alpha House普通房仅可小煮。', tools, rows)
