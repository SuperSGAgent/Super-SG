from pathlib import Path

from api.routes.operations import EXPECTED_DATABASE_REVISION
from api.services import operations as operations_service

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
    assert EXPECTED_DATABASE_REVISION == "20260915_0030"
    assert "service_heartbeats" in operations_source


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
