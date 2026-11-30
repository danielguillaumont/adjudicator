from fastapi.testclient import TestClient

from adjudicator import __version__
from adjudicator.branding import PRODUCT_NAME


def test_health_reports_database(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_version_uses_branding_constant(client: TestClient) -> None:
    assert client.get("/api/version").json() == {"name": PRODUCT_NAME, "version": __version__}


def test_cors_allows_only_loopback_web_origin(client: TestClient) -> None:
    allowed = client.options(
        "/api/health",
        headers={"Origin": "http://127.0.0.1:3000", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    denied = client.options(
        "/api/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in denied.headers
