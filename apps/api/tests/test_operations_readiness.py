from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from api.main import app
from api.routes import operations as operations_routes
from api.routes.operations import EXPECTED_DATABASE_REVISION
from api.services import operations as operations_service
from api.services.migration_contract import expected_database_revision

ROOT = Path(__file__).parents[3]


def test_readiness_is_separate_from_liveness_and_fails_closed() -> None:
    source = (ROOT / "apps/api/src/api/routes/operations.py").read_text()
    main = (ROOT / "apps/api/src/api/main.py").read_text()
    assert '@public_router.get("/ready")' in source
    assert "status_code=503" in source
    assert "SELECT 1" in source
    assert '"mismatch"' in source
    assert "app.include_router(operations_router)" in main


def test_operations_status_exposes_only_configuration_presence() -> None:
    source = (ROOT / "apps/api/src/api/routes/operations.py").read_text()
    assert "LLM_API_KEY_ENV" in source
    assert "llm_provider_configured" in source
    assert "ONEMAP_ROUTE_TOKEN" in source
    assert "route_provider_configured" in source
    assert "ACQUISITION_STORAGE_SERVICE_KEY" in source
    assert "operator_verification_required" in source
    assert '"llm_provider_configured": llm_configured' in source


def test_expected_revision_tracks_active_migration_head() -> None:
    operations_source = (ROOT / "apps/api/src/api/routes/operations.py").read_text()
    graph = ScriptDirectory.from_config(Config(str(ROOT / "apps/api/alembic.ini")))
    assert graph.get_heads() == [EXPECTED_DATABASE_REVISION]
    assert EXPECTED_DATABASE_REVISION == expected_database_revision()
    assert graph.get_revision("20261011_0036") is not None
    assert not any(r.revision.startswith("20260903_") for r in graph.walk_revisions())
    assert "service_heartbeats" in operations_source


@pytest.mark.parametrize(
    ("revisions", "status"),
    [
        ([EXPECTED_DATABASE_REVISION], 200),
        (["20260915_0031"], 503),
        (["20260915_0035"], 503),
        ([], 503),
        ([EXPECTED_DATABASE_REVISION, "20260903_0008"], 503),
    ],
)
def test_readiness_requires_exact_deployed_revision(monkeypatch, revisions, status):
    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def execute(self, _):
            pass

    monkeypatch.setattr(operations_routes, "SessionFactory", Session)
    monkeypatch.setattr(operations_routes, "_database_revisions", lambda _: revisions)
    with TestClient(app) as client:
        response = client.get("/ready")
        assert response.status_code == status
        assert response.json()["checks"]["migration"] == (
            "ok" if status == 200 else "mismatch"
        )
        assert client.get("/health").status_code == 200


def test_readiness_database_failure_is_redacted(monkeypatch):
    def unavailable():
        raise OperationalError("private database endpoint", {}, Exception("credential"))

    monkeypatch.setattr(operations_routes, "SessionFactory", unavailable)
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable", "migration": "unknown"},
    }


def test_forked_release_graph_is_rejected(monkeypatch):
    from alembic.util.exc import CommandError

    def forked(_self):
        raise CommandError("Multiple head revisions")

    monkeypatch.setattr(ScriptDirectory, "get_current_head", forked)
    with pytest.raises(CommandError, match="Multiple head"):
        expected_database_revision()


def test_worker_heartbeat_is_rate_limited_and_uses_upsert(monkeypatch) -> None:
    statements = []

    class _Session:
        def execute(self, statement) -> None:
            statements.append(statement)

    class _Context:
        def __enter__(self):
            return _Session()

        def __exit__(self, *_args) -> None:
            return None

    class _Factory:
        @staticmethod
        def begin():
            return _Context()

    operations_service._last_heartbeat.clear()
    monkeypatch.setattr(operations_service, "SessionFactory", _Factory)
    monkeypatch.setattr(operations_service, "source_sha", lambda: "a" * 40)
    monkeypatch.setattr(operations_service.time, "monotonic", lambda: 100.0)

    first = operations_service.heartbeat_if_due(
        service_name="route_worker",
        instance_id="route-1",
        details={"queues": ["routes"]},
    )
    second = operations_service.heartbeat_if_due(
        service_name="route_worker",
        instance_id="route-1",
        details={"queues": ["routes"]},
    )

    assert first is True
    assert second is False
    assert len(statements) == 1
    assert "ON CONFLICT (service_name, instance_id) DO UPDATE" in str(statements[0])
