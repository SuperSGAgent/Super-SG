"""Same native producer/persist/paused-source/replay protocol, price provenance.

Reuse the frozen predecessor fixture unchanged; assert its already-present
party/month/inquiry source text survives actual normal and TIMEOUT delivery.
Providers/models remain the predecessor's local mocks, allowances unchanged.
"""
import pytest
import test_rental_source_facet_completeness_v9b_postgres as base
from test_source_purpose_claim_boundary_v8_postgres import (  # noqa: F401
    agent,
    postgres_engine,
)


@pytest.mark.parametrize('mode', ['normal', 'timeout'])
def test_real_source_price_producer_persist_paused_source_replay(agent, monkeypatch, mode):  # noqa: F811
    original_post = base.post
    observed = []
    def checked_post(*args, **kwargs):
        response = original_post(*args, **kwargs)
        if response.status_code == 200:
            body = response.json()
            if 'PendingConflict' in body.get('reply', ''):
                assert '两个人住1200一个月，单人价格请询问。' in body['reply'].replace('\n', '')
                observed.append(body['workflow_run_id'])
        return response
    monkeypatch.setattr(base, 'post', checked_post)
    base.test_requested_source_material_then_durable_paused_source_and_replay(agent, monkeypatch, mode)
    assert len(observed) >= 2
