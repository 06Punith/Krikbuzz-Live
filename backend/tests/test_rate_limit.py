from __future__ import annotations

from httpx import AsyncClient

from tests.helpers import GOOD_PASSWORD, signup, unique_email


async def test_sixth_login_attempt_in_rolling_window_is_rate_limited(
    client: AsyncClient,
) -> None:
    # 10 attempts are allowed by the test configuration; the 11th is rejected.
    for _ in range(10):
        response = await client.post(
            "/api/auth/login",
            json={"email": unique_email("rl"), "password": "WhateverPass1"},
        )
        assert response.status_code == 401

    limited = await client.post(
        "/api/auth/login",
        json={"email": unique_email("rl"), "password": "WhateverPass1"},
    )
    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60
    assert "too many" in limited.json()["detail"].lower()


async def test_signup_is_rate_limited_independently(client: AsyncClient) -> None:
    for _ in range(10):
        response = await client.post(
            "/api/auth/signup",
            json={"email": "not-an-email", "password": GOOD_PASSWORD, "name": "Fan"},
        )
        assert response.status_code == 422

    limited = await client.post(
        "/api/auth/signup",
        json={"email": "not-an-email", "password": GOOD_PASSWORD, "name": "Fan"},
    )
    assert limited.status_code == 429
    assert "retry-after" in limited.headers


async def test_authenticated_endpoints_not_blocked_by_login_limiter(
    client: AsyncClient,
) -> None:
    fan = await signup(client)
    for _ in range(10):
        await client.post(
            "/api/auth/login", json={"email": "x@example.com", "password": "BadPass1"}
        )
    blocked = await client.post(
        "/api/auth/login", json={"email": "x@example.com", "password": "BadPass1"}
    )
    assert blocked.status_code == 429

    me = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {fan['token']}"}
    )
    assert me.status_code == 200
