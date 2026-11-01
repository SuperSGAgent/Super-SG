import pytest

from api.domain.rental_selection import (
    bounded_selection_ids,
    requested_selection_count,
    selection_limit,
)


@pytest.mark.parametrize('message,count', [
    ('请先比较两套的房间条件和公共交通', 2), ('比较两套房源，不要多于两套', 2),
    ('只比较刚才两套', 2), ('只比较刚才的两套', 2), ('给我2个选择', 2), ('请列出一套', 1),
    ('compare two listings', 2), ('please show me exactly two options', 2),
    ('compare 4 listings', 4), ('比较三套', 3),
])
def test_literal_affirmative_cardinality_keeps_exact_provenance(message,count):
    request = requested_selection_count(message)
    assert request and request.count == count
    assert message[request.start:request.end] == request.quote
    assert len(bounded_selection_ids(message, ('a', 'b', 'c', 'd'))) == min(count, 3)


@pytest.mark.parametrize('message', [
    '“比较两套”', '如果有空，比较两套', '他说，比较两套', '不要比较两套',
    '比较两套是什么意思？', 'do not compare two listings', 'if needed, compare two listings',
    '比较一两套', '比较两三套', '比较两套或三套', 'compare two or three listings', '预算1200，2人入住，11月比较房源',
    '这两套昨天比较过', '比较两套还是三套？', '有人说“比较两套”，我没有要求',
])
def test_non_affirmative_or_ambiguous_count_does_not_bind(message):
    assert requested_selection_count(message) is None
    assert selection_limit(message) == 3
