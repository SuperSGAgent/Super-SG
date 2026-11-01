"""Retain the unmodified original producer/consumer contract as an actual chain."""
import json
import os
from pathlib import Path

import test_conversation_agent_postgres as original
from test_conversation_agent_postgres import agent, postgres_engine  # noqa: F401


def test_legacy_preview_pause_source_consumer_and_replay_remain_authoritative(agent, monkeypatch):  # noqa: F811
    captured = []
    post = original.post
    def tracked(*args, **kwargs):
        response = post(*args, **kwargs)
        captured.append({'input': args[1], 'status': response.status_code, 'response': response.json()})
        return response
    monkeypatch.setattr(original, 'post', tracked)
    original.test_paused_old_source_consultation_reads_only_owned_detail_and_stays_paused(agent, monkeypatch)
    assert len(captured) == 4
    preview, paused, consumed, replay = captured
    assert preview['response']['advisor']['candidate_ids']
    assert paused['response']['conversation_agent']['final_answer_valid']
    assert consumed['response']['conversation_agent']['tool_calls'] == 1
    assert consumed['response']['conversation_agent']['final_answer_valid']
    assert replay['response']['replayed'] and replay['response']['reply'] == consumed['response']['reply']
    if prefix := os.getenv('SOURCE_COMPATIBILITY_PROOF_PATH'):
        out = Path(prefix + '.private.json')
        assert not out.exists()
        out.write_text(json.dumps({'scope': 'Unmodified legacy public preview→pause→source consumer→replay; local deterministic provider fixtures only', 'turns': captured}, ensure_ascii=False, indent=2))
        out.chmod(0o600)
