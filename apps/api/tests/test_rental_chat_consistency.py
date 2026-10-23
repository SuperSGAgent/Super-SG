"""SPEC069: retired stateless requests cannot re-enter semantic repair."""
import pytest
from fastapi import HTTPException

from api.routes.rental_chat import RentalChatRequest, rental_chat


def test_stateless_legacy_protocol_is_retired_without_model_or_state_write():
    # The handler rejects before entering a service/session/model boundary.
    with pytest.raises(HTTPException) as caught:
        rental_chat(RentalChatRequest(messages=[{'role': 'user', 'content': '哪里租房便宜？'}]), None)
    assert caught.value.status_code == 410
    assert caught.value.detail['code'] == 'RENTAL_CHAT.LEGACY_PROTOCOL_RETIRED'
    assert 'task_id' in caught.value.detail['message']


def test_partial_authoritative_request_is_not_reinterpreted_as_legacy():
    with pytest.raises(HTTPException) as caught:
        rental_chat(RentalChatRequest(message='哪里租房便宜？', messages=[{'role': 'user', 'content': 'NUS在哪里'}]), None)
    assert caught.value.status_code == 422
    assert caught.value.detail['code'] == 'PREFERENCE.AUTHORITATIVE_REQUEST_INCOMPLETE'
