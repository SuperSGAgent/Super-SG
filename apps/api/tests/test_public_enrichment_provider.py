from unittest.mock import patch

import pytest
from test_commute_routes import _response

from api.enrichment.providers import (
    AddressProviderAuthenticationError,
    AddressProviderRateLimitError,
    AddressProviderServerError,
    OneMapAddressProvider,
)


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, AddressProviderAuthenticationError),
        (403, AddressProviderAuthenticationError),
        (429, AddressProviderRateLimitError),
        (503, AddressProviderServerError),
    ],
)
def test_search_auth_rate_and_server_failures_are_distinct_without_body_or_token(
    status, expected
):
    with (
        patch(
            "api.enrichment.providers.httpx.get",
            return_value=_response({"error": "not a public fact"}, status),
        ),
        pytest.raises(expected) as caught,
    ):
        OneMapAddressProvider(token="fixture-only-secret").resolve("123456")
    assert "fixture-only-secret" not in str(caught.value) and "123456" not in str(
        caught.value
    )
