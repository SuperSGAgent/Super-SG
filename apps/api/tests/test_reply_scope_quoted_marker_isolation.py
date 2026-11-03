"""A mentioned reply marker cannot suppress an independent current STOP."""

import pytest

from api.domain.rental_followthrough import rental_search_control


@pytest.mark.parametrize('message', [
    '请不要采用“这一轮只解释已有依据”这句话，现在先别找新房。',
    '“这一轮只解释已有依据”只是上次的说法，但现在先别找新房。',
])
def test_same_sentence_mentioned_marker_does_not_cancel_actual_current_stop(message):
    assert rental_search_control(message) == 'pause'
