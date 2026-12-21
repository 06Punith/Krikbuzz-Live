from __future__ import annotations

from httpx import AsyncClient


async def test_health_returns_exact_contract(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["content-type"].startswith("application/json")


async def test_readiness_reports_real_dependencies(client: AsyncClient) -> None:
    response = await client.get("/api/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}


async def test_root_discovery_document(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["health"] == "/api/health"
    assert body["docs"] == "/docs"


async def test_openapi_exposes_required_auth_paths(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for path in (
        "/api/health",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/matches",
    ):
        assert path in paths, f"missing OpenAPI path {path}"
