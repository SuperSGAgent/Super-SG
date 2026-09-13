from __future__ import annotations

import io
import json

from api.acquisition import property_type
from api.acquisition.property_type import HdbPropertyResolver


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def test_hdb_resolver_matches_block_and_locality_against_official_records(monkeypatch) -> None:
    payload = {
        "result": {
            "records": [
                {"blk_no": "574", "street": "ANG MO KIO AVE 10"},
                {"blk_no": "574", "street": "CHOA CHU KANG ST 52"},
            ]
        }
    }
    monkeypatch.setattr(
        property_type,
        "urlopen",
        lambda *_args, **_kwargs: _Response(json.dumps(payload).encode()),
    )

    result = HdbPropertyResolver().resolve("宏茂桥大牌574普通房")

    assert result is not None
    assert result.property_type == "hdb_block"
    assert result.matched_address == "BLK 574 ANG MO KIO AVE 10"


def test_hdb_resolver_does_not_guess_when_block_is_ambiguous(monkeypatch) -> None:
    payload = {
        "result": {
            "records": [
                {"blk_no": "574", "street": "ANG MO KIO AVE 10"},
                {"blk_no": "574", "street": "CHOA CHU KANG ST 52"},
            ]
        }
    }
    monkeypatch.setattr(
        property_type,
        "urlopen",
        lambda *_args, **_kwargs: _Response(json.dumps(payload).encode()),
    )

    assert HdbPropertyResolver().resolve("大牌574普通房") is None


def test_hdb_resolver_normalizes_a_postcode_with_onemap_before_hdb_lookup(
    monkeypatch,
) -> None:
    def response_for(request, **_kwargs):
        if "onemap.gov.sg" in request.full_url:
            payload = {
                "results": [
                    {
                        "POSTAL": "531988",
                        "BLK_NO": "988A",
                        "ROAD_NAME": "BUANGKOK GREEN",
                    }
                ]
            }
        else:
            payload = {
                "result": {
                    "records": [
                        {"blk_no": "988A", "street": "BUANGKOK GREEN"}
                    ]
                }
            }
        return _Response(json.dumps(payload).encode())

    monkeypatch.setattr(property_type, "urlopen", response_for)

    result = HdbPropertyResolver().resolve("邮编531988普通房")

    assert result is not None
    assert result.property_type == "hdb_block"
    assert result.source.endswith("+onemap_address_search")
