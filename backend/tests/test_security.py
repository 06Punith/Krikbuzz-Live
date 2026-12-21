from __future__ import annotations

from httpx import AsyncClient

from tests.helpers import GOOD_PASSWORD, signup


async def test_api_security_headers_are_present(client: AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in response.headers["permissions-policy"]
    assert "strict-transport-security" not in response.headers  # non-production


async def test_request_id_is_generated_or_echoed_safely(client: AsyncClient) -> None:
    generated = await client.get("/api/health")
    assert len(generated.headers["x-request-id"]) == 32

    echoed = await client.get("/api/health", headers={"X-Request-ID": "fan-request-42"})
    assert echoed.headers["x-request-id"] == "fan-request-42"

    suspicious = "x" * 100
    replaced = await client.get("/api/health", headers={"X-Request-ID": suspicious})
    assert replaced.headers["x-request-id"] != suspicious
    assert len(replaced.headers["x-request-id"]) == 32


async def test_cors_allows_configured_origin_only(client: AsyncClient) -> None:
    allowed = await client.options(
        "/api/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    denied = await client.options(
        "/api/auth/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert denied.headers.get("access-control-allow-origin") is None

    simple = await client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert simple.headers.get("access-control-allow-origin") is None


async def test_login_sql_injection_payloads_are_rejected(client: AsyncClient) -> None:
    await signup(client)
    injections = [
        {"email": "fan@example.com' OR '1'='1", "password": "anything1"},
        {"email": "fan@example.com", "password": "' OR '1'='1"},
        {"email": "fan@example.com'; DROP TABLE users; --", "password": GOOD_PASSWORD},
    ]
    for payload in injections:
        response = await client.post("/api/auth/login", json=payload)
        # Non-email shapes fail validation; password strings are parameterized.
        assert response.status_code in (401, 422), payload
    # The users table is still intact after the injection attempts.
    assert (await client.get("/api/health/ready")).status_code == 200


async def test_auth_responses_never_expose_password_material(
    client: AsyncClient,
) -> None:
    response = await client.post(
        "/api/auth/signup",
        json={
            "email": "noleak@example.com",
            "password": GOOD_PASSWORD,
            "name": "No Leak",
        },
    )
    assert response.status_code == 200
    body = response.text
    assert GOOD_PASSWORD not in body
    assert "argon2" not in body
    assert "password_hash" not in body
    assert "$argon2" not in body


async def test_docs_available_without_api_csp(client: AsyncClient) -> None:
    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert "swagger" in docs.text.lower()
    assert "content-security-policy" not in docs.headers
