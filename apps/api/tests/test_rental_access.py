import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.llm.chatgpt_plan import ORIGIN
from api.llm.contracts import LLMErrorCode, LLMRuntimeError, ModelEndpoint
from api.main import app
from api.routes import rental_chat
from api.security.auth import AuthenticatedPrincipal, authorize_listing_search
from api.services import rental_access


def setup_release(monkeypatch, *, key="", membership=False):
    endpoint = ModelEndpoint(provider_type="openai", base_url=ORIGIN if membership else "https://api.openai.com/v1",
        model="test-model", api_key=key, api_key_env=None if membership else "TEST_ONLY_KEY",
        capabilities={"chatgpt_plan": membership}, membership_authorized=membership)
    resolved = SimpleNamespace(primary=endpoint)
    resolver = MagicMock(return_value=resolved)
    monkeypatch.setattr(rental_access, "resolve_agent_release", resolver)
    plan = MagicMock(return_value=SimpleNamespace(served=resolved))
    monkeypatch.setattr(rental_access, "resolve_agent_release_plan", plan)
    monkeypatch.setattr(settings, "CHATGPT_PLAN_LOCAL_ENABLED", True)
    monkeypatch.setattr(settings, "CHATGPT_PLAN_TEST_USER_ID", "owner")
    return resolver, plan


def test_guest_missing_key_explains_sign_in_without_changing_authorization(monkeypatch):
    resolver, plan = setup_release(monkeypatch)
    session = MagicMock()
    result = rental_access.rental_conversation_access(session, user_id="guest", is_guest=True)
    assert result.model_dump() == {"available": False, "code": "RENTAL.SIGN_IN_REQUIRED", "sign_in_required": True}
    resolver.assert_called_once_with(session, user_id="guest", task_id=None)
    plan.assert_not_called()
    session.add.assert_not_called()
    session.commit.assert_not_called()


def test_ordinary_account_missing_key_does_not_promise_login_will_fix_it(monkeypatch):
    setup_release(monkeypatch)
    result = rental_access.rental_conversation_access(MagicMock(), user_id="other", is_guest=False)
    assert not result.available and not result.sign_in_required and result.code == "LLM.NOT_CONFIGURED"


def test_guest_with_configured_default_is_not_blanket_banned(monkeypatch):
    setup_release(monkeypatch, key="test-only-key")
    assert rental_access.rental_conversation_access(MagicMock(), user_id="guest", is_guest=True).available


def test_selected_task_uses_its_actual_release_plan_not_account_default(monkeypatch):
    resolver, plan = setup_release(monkeypatch, key="test-only-key")
    task = uuid4()
    session = MagicMock()
    assert rental_access.rental_conversation_access(session, user_id="owner", is_guest=False, task_id=task).available
    resolver.assert_not_called()
    plan.assert_called_once_with(session, user_id="owner", task_id=task)


@pytest.mark.parametrize("code", [LLMErrorCode.RATE_LIMITED, LLMErrorCode.CAPABILITY_UNSUPPORTED])
def test_runtime_controls_fail_closed_without_sign_in_loop(monkeypatch, code):
    resolver, _ = setup_release(monkeypatch)
    resolver.side_effect = LLMRuntimeError(code)
    result = rental_access.rental_conversation_access(MagicMock(), user_id="guest", is_guest=True)
    assert not result.available and result.code == code.value and not result.sign_in_required


def test_membership_requires_actual_existing_credential_file(monkeypatch, tmp_path):
    setup_release(monkeypatch, membership=True)
    monkeypatch.setattr(settings, "APP_ENV", "local")
    credential = tmp_path / "test-only.json"
    monkeypatch.setattr(settings, "CHATGPT_PLAN_CREDENTIALS_FILE", str(credential))
    assert not rental_access.rental_conversation_access(MagicMock(), user_id="owner", is_guest=False).available
    credential.write_text("{}")
    credential.chmod(0o600)
    assert not rental_access.rental_conversation_access(MagicMock(), user_id="owner", is_guest=False).available
    credential.write_text(json.dumps({"scope": "chatgpt.tokens.use.direct", "client_id": "oaiapp_test_only",
        "subject": "test-only-owner", "access_token": "not-a-real-token", "saved_at": time.time(), "expires_in": 3600}))
    assert rental_access.rental_conversation_access(MagicMock(), user_id="owner", is_guest=False).available


def test_extraction_rollout_cannot_admit_conversational_request(monkeypatch):
    _, plan = setup_release(monkeypatch, key="test-only-key")
    plan.return_value.rollout_id = uuid4()
    result = rental_access.rental_conversation_access(MagicMock(), user_id="owner", is_guest=False, task_id=uuid4())
    assert not result.available and result.code == "ROLLOUT.CONVERSATION_MIGRATION_REQUIRED"


@pytest.mark.parametrize("scope", [None, [], {"scope": "private-malformed-value"}])
def test_malformed_credential_scope_is_safe_unavailable_not_server_error(monkeypatch, tmp_path, scope):
    setup_release(monkeypatch, membership=True)
    monkeypatch.setattr(settings, "APP_ENV", "local")
    path = tmp_path / "test-only.json"
    path.write_text(json.dumps({"scope": scope}))
    path.chmod(0o600)
    monkeypatch.setattr(settings, "CHATGPT_PLAN_CREDENTIALS_FILE", str(path))
    result = rental_access.rental_conversation_access(MagicMock(), user_id="owner", is_guest=False)
    assert not result.available and result.code == "LLM.AUTHENTICATION_FAILED"
    assert "private" not in result.model_dump_json()


def test_http_access_requires_verified_identity_and_hides_foreign_tasks(monkeypatch):
    client = TestClient(app)
    assert client.get("/api/v1/rental-chat/access").status_code == 401
    principal = AuthenticatedPrincipal(subject="owner", claims={"role": "authenticated"})
    app.dependency_overrides[authorize_listing_search] = lambda: principal
    monkeypatch.setattr(rental_chat, "SessionFactory", MagicMock())
    monkeypatch.setattr(rental_chat, "rental_conversation_access", MagicMock(side_effect=LookupError("foreign")))
    try:
        response = client.get("/api/v1/rental-chat/access", params={"task_id": str(uuid4())})
        assert response.status_code == 404
        assert response.json() == {"detail": {"code": "USER_TASK.NOT_FOUND"}}
    finally:
        app.dependency_overrides.clear()
