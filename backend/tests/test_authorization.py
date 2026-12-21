from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError

from app.db.session import get_session_factory
from app.models.user import User
from tests.helpers import (
    GOOD_PASSWORD,
    auth_header,
    create_user_direct,
    signup,
    unique_email,
)


async def _login(client: AsyncClient, email: str) -> dict:
    response = await client.post(
        "/api/auth/login", json={"email": email, "password": GOOD_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_admin_overview_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/admin/overview")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


async def test_fan_cannot_access_admin_overview(client: AsyncClient) -> None:
    fan = await signup(client)
    response = await client.get(
        "/api/admin/overview", headers=auth_header(fan["token"])
    )
    assert response.status_code == 403
    assert "administrator" in response.json()["detail"].lower()


async def test_admin_can_access_admin_overview_with_real_counts(
    client: AsyncClient,
) -> None:
    admin = await create_user_direct(role="admin", name="Match Admin")
    fan_one = await signup(client)
    await signup(client)

    login = await _login(client, str(admin.email))
    assert login["user"]["role"] == "admin"
    response = await client.get(
        "/api/admin/overview", headers=auth_header(login["token"])
    )
    assert response.status_code == 200
    body = response.json()
    assert body["users"] == {"total": 3, "fans": 2, "admins": 1}
    assert body["environment"] == "test"
    assert body["server_time_utc"].endswith("Z") or "+00:00" in body["server_time_utc"]

    fan_attempt = await client.get(
        "/api/admin/overview", headers=auth_header(fan_one["token"])
    )
    assert fan_attempt.status_code == 403


async def test_admin_token_is_revoked_on_logout(client: AsyncClient) -> None:
    admin = await create_user_direct(role="admin")
    login = await _login(client, str(admin.email))
    headers = auth_header(login["token"])
    assert (await client.get("/api/admin/overview", headers=headers)).status_code == 200

    assert (await client.post("/api/auth/logout", headers=headers)).status_code == 204
    assert (await client.get("/api/admin/overview", headers=headers)).status_code == 401


async def test_demoted_admin_loses_access_immediately(client: AsyncClient) -> None:
    admin = await create_user_direct(role="admin")
    login = await _login(client, str(admin.email))
    headers = auth_header(login["token"])

    async with get_session_factory()() as session:
        user = await session.get(User, admin.id)
        assert user is not None
        user.role = "fan"
        await session.commit()

    # Same token; server reloads the role from PostgreSQL.
    response = await client.get("/api/admin/overview", headers=headers)
    assert response.status_code == 403


async def test_matches_endpoint_is_public_and_returns_array(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/matches")
    assert response.status_code == 200
    assert response.json() == []


async def test_email_uniqueness_enforced_by_database_constraint(
    client: AsyncClient,
) -> None:
    email = unique_email("unique")
    await signup(client, email=email)
    # Bypass the API check and rely on the database constraint.
    async with get_session_factory()() as session:
        session.add(
            User(
                email=email,
                name="Duplicate",
                password_hash="not-a-real-hash",
                role="fan",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
