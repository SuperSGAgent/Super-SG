import json
import time
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import BaseModel

from api.config import settings
from api.llm import chatgpt_plan, releases
from api.llm.contracts import LLMErrorCode, LLMRuntimeError, ModelEndpoint
from api.llm.openai_compatible import OpenAICompatibleAdapter
from api.llm.runtime import AgentRuntime
from api.routes.admin_llm import LLMProfileInput, activate_profile


class Result(BaseModel):
    reply: str


@pytest.fixture
def local(monkeypatch, tmp_path):
    record = {
        "access_token": "private-access",
        "refresh_token": "private-refresh",
        "scope": "chatgpt.tokens.use.direct",
        "subject": "verified-user",
        "client_id": "oaiapp_test",
        "saved_at": time.time(),
        "expires_in": 3600,
    }
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps(record))
    path.chmod(0o600)
    monkeypatch.setattr(settings, "APP_ENV", "test")
    monkeypatch.setattr(settings, "CHATGPT_PLAN_LOCAL_ENABLED", True)
    monkeypatch.setattr(settings, "CHATGPT_PLAN_CREDENTIALS_FILE", str(path))
    return path


def endpoint():
    return ModelEndpoint(
        "openai",
        chatgpt_plan.ORIGIN,
        "gpt-6.1-sol",
        "",
        None,
        {"chatgpt_plan": True, "json_object": True},
        True,
    )


def finished(content='{"reply":"ok"}', **extra):
    return {
        "type": "response.completed",
        "response": {
            "status": "completed",
            "model": "actual-model",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": content}],
                }
            ],
            "usage": {"input_tokens": 5, "output_tokens": 4, "total_tokens": 9},
            **extra,
        },
    }


def mock_stream(monkeypatch, events, status=200):
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(
            status, text="".join("data: " + json.dumps(e) + "\n\n" for e in events)
        )

    factory = httpx.Client
    monkeypatch.setattr(
        chatgpt_plan.httpx,
        "Client",
        lambda **kw: factory(transport=httpx.MockTransport(handler), **kw),
    )
    return captured


def generate(ep=None):
    return OpenAICompatibleAdapter().generate_structured(
        ep or endpoint(),
        messages=[
            {"role": "system", "content": "Return JSON"},
            {"role": "user", "content": "hello"},
        ],
        response_model=Result,
        schema_name="result",
        temperature=0,
        max_output_tokens=200,
        timeout_seconds=2,
    )


def test_official_wire_and_terminal_validation(local, monkeypatch):
    calls = mock_stream(monkeypatch, [finished()])
    value, result = generate()
    assert value.reply == "ok" and result.model == "actual-model"
    assert result.usage.total_tokens == 9
    payload = json.loads(calls[0].content)
    assert str(calls[0].url) == chatgpt_plan.ORIGIN + "/responses"
    assert payload["store"] is False and payload["stream"] is True
    assert payload["input"][0]["role"] == "developer"
    assert payload["text"]["format"] == {"type": "json_object"}
    assert (
        not {"temperature", "max_tokens", "max_output_tokens", "previous_response_id"}
        & payload.keys()
    )


@pytest.mark.parametrize(
    "events",
    [
        [],
        [{"type": "response.output_text.delta", "delta": "hello"}],
        [{"type": "response.incomplete"}],
        [finished(status="incomplete")],
        [
            finished(),
            {"type": "response.failed", "response": {"error": {"code": "failed"}}},
        ],
        [finished(), finished()],
        [finished("not json")],
        [finished('{"not_reply":"x"}')],
        [finished(usage={"output_tokens": 99999})],
        [{"type": "response.output_text.delta", "delta": "x" * 3201}],
    ],
)
def test_partial_failed_or_invalid_output_never_succeeds(local, monkeypatch, events):
    mock_stream(monkeypatch, events)
    with pytest.raises(LLMRuntimeError):
        generate()


@pytest.mark.parametrize(
    "status,code",
    [
        (401, LLMErrorCode.AUTHENTICATION_FAILED),
        (429, LLMErrorCode.RATE_LIMITED),
        (500, LLMErrorCode.UPSTREAM_FAILED),
    ],
)
def test_http_failures_are_safe_and_not_retried(local, monkeypatch, status, code):
    calls = mock_stream(monkeypatch, [], status)
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code == code and not error.value.retryable
    assert len(calls) == 1 and "private" not in str(error.value)


def test_completed_event_can_omit_output_already_sent_as_deltas(local, monkeypatch):
    mock_stream(
        monkeypatch,
        [
            {"type": "response.output_text.delta", "delta": '{"reply":'},
            {"type": "response.output_text.delta", "delta": '"ok"}'},
            finished(output=[]),
        ],
    )
    value, _ = generate()
    assert value.reply == "ok"


def test_midstream_membership_quota(local, monkeypatch):
    mock_stream(
        monkeypatch,
        [
            {
                "type": "response.failed",
                "response": {
                    "error": {"code": "subscription_sharing_usage_limit_exceeded"}
                },
            }
        ],
    )
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code == LLMErrorCode.RATE_LIMITED


@pytest.mark.parametrize(
    "change",
    [
        {"membership_authorized": False},
        {"base_url": "https://evil.invalid/v1"},
        {"api_key": "api-secret"},
        {"api_key_env": "API_KEY"},
    ],
)
def test_transport_fails_closed_without_authorized_local_context(
    local, monkeypatch, change
):
    calls = mock_stream(monkeypatch, [finished()])
    with pytest.raises(LLMRuntimeError):
        generate(replace(endpoint(), **change))
    assert not calls


def test_production_and_insecure_credentials_rejected(local, monkeypatch):
    calls = mock_stream(monkeypatch, [finished()])
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(LLMRuntimeError):
        generate()
    monkeypatch.setattr(settings, "APP_ENV", "test")
    local.chmod(0o644)
    with pytest.raises(LLMRuntimeError):
        generate()
    assert not calls


def test_refresh_is_atomic_and_uses_own_registration(local, monkeypatch):
    record = json.loads(local.read_text())
    record["saved_at"] = 0
    local.write_text(json.dumps(record))
    factory = httpx.Client

    def handler(request):
        assert str(request.url) == chatgpt_plan.TOKEN_ENDPOINT
        assert b"client_id=oaiapp_test" in request.content
        return httpx.Response(
            200,
            json={
                "access_token": "renewed",
                "refresh_token": "rotated",
                "expires_in": 3600,
                "scope": "chatgpt.tokens.use.direct",
            },
        )

    monkeypatch.setattr(
        chatgpt_plan.httpx,
        "Client",
        lambda **kw: factory(transport=httpx.MockTransport(handler), **kw),
    )
    assert chatgpt_plan._access_token(2) == "renewed"
    saved = json.loads(local.read_text())
    assert saved["refresh_token"] == "rotated" and saved["subject"] == "verified-user"
    assert local.stat().st_mode & 0o777 == 0o600


def test_membership_never_falls_back_to_paid_provider(local, monkeypatch):
    release = releases.ResolvedAgentRelease(
        None,
        "test",
        "v1",
        endpoint(),
        replace(endpoint(), capabilities={}),
        {},
        releases.DEFAULT_POLICY,
        True,
    )
    runtime = AgentRuntime(release)
    calls = []

    def fail(ep, **kwargs):
        calls.append(ep)
        raise LLMRuntimeError(LLMErrorCode.TIMEOUT, retryable=True)

    monkeypatch.setattr(runtime.adapter, "generate_text", fail)
    with pytest.raises(LLMRuntimeError):
        runtime.generate_text(role="rental_intake", messages=[])
    assert len(calls) == 1


@pytest.mark.parametrize("scope", ["task_allowlist", "owner_account"])
def test_only_unpinned_owned_authorized_task_can_select_release(local, monkeypatch, scope):
    monkeypatch.setattr(settings, "CHATGPT_PLAN_LOCAL_SCOPE", scope)
    task_id, release_id = uuid4(), uuid4()
    monkeypatch.setattr(settings, "CHATGPT_PLAN_TEST_TASK_IDS", str(task_id))
    monkeypatch.setattr(settings, "CHATGPT_PLAN_TEST_USER_ID", "owner")
    monkeypatch.setattr(settings, "CHATGPT_PLAN_TEST_RELEASE_ID", str(release_id))
    task = SimpleNamespace(agent_release_id=None, status="active", task_type="find_home")
    item = SimpleNamespace(
        id=release_id,
        name="probe",
        version=1,
        protocol_version="v1",
        status="staged",
        is_default=False,
        model_profile_snapshot={
            "provider_type": "openai",
            "base_url": chatgpt_plan.ORIGIN,
            "model": "gpt-6.1-sol",
            "capabilities": {"chatgpt_plan": True},
        },
        fallback_model_profile_snapshot=None,
        behavior_profile_snapshot={},
        policy_profile_snapshot={},
    )
    session = SimpleNamespace(scalar=lambda query: task, get=lambda *args: item)
    monkeypatch.setattr(releases, "assert_runtime_available", lambda *args: None)
    another=releases._local_membership_release(session,user_id="owner",task_id=uuid4())
    if scope == "owner_account":
        assert another is not None
        assert releases._local_membership_release(session,user_id="other",task_id=task_id) is None
        assert releases._local_membership_release(session,user_id="owner",task_id=None) is not None
    else:
        assert another is None
        with pytest.raises(LLMRuntimeError):
            releases._local_membership_release(session,user_id="other",task_id=task_id)
    chosen = releases._local_membership_release(
        session, user_id="owner", task_id=task_id
    )
    assert chosen.id == release_id and chosen.primary.membership_authorized
    monkeypatch.setattr(settings,"APP_ENV","production")
    with pytest.raises(LLMRuntimeError):
        releases._local_membership_release(session,user_id="owner",task_id=task_id)
    monkeypatch.setattr(settings,"APP_ENV","test")
    task.agent_release_id = uuid4()
    with pytest.raises(LLMRuntimeError):
        releases._local_membership_release(session, user_id="owner", task_id=task_id)


def test_membership_profile_cannot_be_global_default(local):
    from fastapi import HTTPException

    profile = LLMProfileInput(
        name="test",
        provider_type="openai",
        base_url=chatgpt_plan.ORIGIN,
        model="gpt-6.1-sol",
        capabilities={"chatgpt_plan": True},
    )
    assert profile.api_key_env is None
    session = SimpleNamespace(
        get=lambda *args: SimpleNamespace(capabilities={"chatgpt_plan": True})
    )
    with pytest.raises(HTTPException) as error:
        activate_profile(uuid4(), SimpleNamespace(), session)
    assert error.value.status_code == 409


def test_membership_cannot_claim_local_only_data_egress(local):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        LLMProfileInput(name="test", provider_type="openai", base_url=chatgpt_plan.ORIGIN,
            model="gpt-6.1-sol", capabilities={"chatgpt_plan":True}, data_egress_policy="local_only")


def test_explicit_reasoning_policy_uses_responses_effort_not_paid_tier(local, monkeypatch):
    calls = mock_stream(monkeypatch, [finished()])
    _, result = OpenAICompatibleAdapter().generate_structured(endpoint(),
        messages=[{'role': 'user', 'content': 'Return JSON'}], response_model=Result,
        schema_name='result', temperature=0, max_output_tokens=200, timeout_seconds=2,
        reasoning_effort='low')
    payload = json.loads(calls[0].content)
    assert payload['reasoning'] == {'effort': 'low'}
    assert 'service_tier' not in payload
    assert result.usage.total_tokens == 9


def test_unsupported_reasoning_setting_never_falls_back_to_billing(local):
    with pytest.raises(LLMRuntimeError) as error:
        chatgpt_plan.generate_membership_response(endpoint(), messages=[],
            max_output_tokens=200, timeout_seconds=1, reasoning_effort='minimal')
    assert error.value.code == LLMErrorCode.CAPABILITY_UNSUPPORTED


def interrupted_stream(monkeypatch, events, *, suffix=b"", clock=None):
    """No sockets, sleeps or real credentials; interrupt after delivered SSE bytes."""
    state = {"calls": 0, "terminal_bytes_sent": False, "closed": False}

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            for event in events:
                yield ("data: " + json.dumps(event) + "\n\n").encode()
                if event.get("type") == "response.completed":
                    state["terminal_bytes_sent"] = True
            if suffix:
                yield suffix
            if clock is not None:
                clock[0] = 3.0
                yield b": keepalive\n\n"
            else:
                raise httpx.ReadTimeout("private upstream body must not be logged")

        def close(self):
            state["closed"] = True

    def handler(request):
        state["calls"] += 1
        return httpx.Response(200, stream=Stream())

    factory = httpx.Client
    monkeypatch.setattr(
        chatgpt_plan.httpx, "Client",
        lambda **kw: factory(transport=httpx.MockTransport(handler), **kw),
    )
    return state


@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("deadline", [False, True])
def test_timeout_diagnosis_distinguishes_terminal_not_stream_acceptance(
    local, monkeypatch, caplog, completed, deadline
):
    clock = [0.0] if deadline else None
    if clock is not None:
        monkeypatch.setattr(chatgpt_plan.time, "monotonic", lambda: clock[0])
    state = interrupted_stream(
        monkeypatch, [finished()] if completed else [], clock=clock
    )
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code == LLMErrorCode.TIMEOUT
    assert error.value.generation is None  # EOF/consistency still unproven.
    assert state == {"calls": 1, "terminal_bytes_sent": completed, "closed": True}
    diagnostics = [r for r in caplog.records if r.message.startswith("membership_transport_timeout ")]
    assert len(diagnostics) == 1
    record = diagnostics[0]
    assert record.transport_phase == "response_stream"
    assert record.validated_terminal_seen is completed
    assert 0 <= record.remaining_seconds <= 2
    assert record.timeout_kind == ("deadline" if deadline else "read")
    assert "private" not in caplog.text and "reply" not in caplog.text


@pytest.mark.parametrize("events", [
    [finished(), finished()],
    [finished(), {"type": "response.failed", "response": {"error": {"code": "failed"}}}],
    [{"type": "response.output_text.delta", "delta": "different"}, finished()],
    [finished(status="incomplete")],
])
def test_stream_conflict_is_not_reclassified_as_tail_timeout(local, monkeypatch, events):
    state = interrupted_stream(monkeypatch, events)
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code != LLMErrorCode.TIMEOUT
    assert error.value.generation is None and state["calls"] == 1 and state["closed"]


@pytest.mark.parametrize("phase,exception,kind", [
    ("credentials", LLMRuntimeError(LLMErrorCode.TIMEOUT), "deadline"),
    ("credentials", httpx.ReadTimeout("private refresh token"), "read"),
    ("response_headers", httpx.ConnectTimeout("private request"), "connect"),
    ("response_headers", httpx.ReadTimeout("private response"), "read"),
    ("response_headers", httpx.WriteTimeout("private request"), "write"),
    ("response_headers", httpx.PoolTimeout("private pool"), "pool"),
])
def test_timeout_diagnosis_phase_is_not_invented_from_elapsed_time(
    local, monkeypatch, caplog, phase, exception, kind
):
    calls = []

    def fail(*args, **kwargs):
        calls.append(phase)
        raise exception

    if phase == "credentials":
        monkeypatch.setattr(chatgpt_plan, "_access_token", fail)
    else:
        factory = httpx.Client
        monkeypatch.setattr(chatgpt_plan.httpx, "Client",
            lambda **kw: factory(transport=httpx.MockTransport(fail), **kw))
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code == LLMErrorCode.TIMEOUT and error.value.generation is None
    assert calls == [phase]
    record, = [r for r in caplog.records if r.message.startswith("membership_transport_timeout ")]
    assert record.transport_phase == phase
    assert record.validated_terminal_seen is False and record.timeout_kind == kind
    assert "private" not in caplog.text
    assert json.loads(record.message.split(" ", 1)[1]) == {
        "transport_phase": phase, "validated_terminal_seen": False,
        "remaining_seconds": record.remaining_seconds, "timeout_kind": kind,
    }


@pytest.mark.parametrize("suffix", [b"data: {", b"data: [DONE]\n\n"])
def test_partial_or_done_tail_timeout_does_not_make_stream_accepted(
    local, monkeypatch, caplog, suffix
):
    state = interrupted_stream(monkeypatch, [finished()], suffix=suffix)
    with pytest.raises(LLMRuntimeError) as error:
        generate()
    assert error.value.code == LLMErrorCode.TIMEOUT and error.value.generation is None
    assert state["closed"] and state["calls"] == 1
    record, = [r for r in caplog.records if r.message.startswith("membership_transport_timeout ")]
    assert record.validated_terminal_seen is True
