from fastapi.testclient import TestClient

from api.main import app, parse_frontend_origins


def test_health() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "super-api"}


def test_cors_preflight() -> None:
    response = TestClient(app).options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_parse_frontend_origins_supports_multiple_local_hosts() -> None:
    assert parse_frontend_origins(
        "http://localhost:3000, http://127.0.0.1:3000"
    ) == ["http://localhost:3000", "http://127.0.0.1:3000"]
