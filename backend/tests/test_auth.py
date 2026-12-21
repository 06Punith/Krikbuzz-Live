from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.session import get_session_factory
from app.models.user import User
from tests.helpers import (
    GOOD_PASSWORD,
    OTHER_PASSWORD,
    auth_header,
    signup,
    unique_email,
)


async def _load_user_by_email(email: str) -> User:
    async with get_session_factory()() as session:
        result = await session.execute(select(User).where(User.email == email.lower()))
        return result.scalar_one()


def _forge_token(user_id: uuid.UUID, **overrides: object) -> str:
    settings = get_settings()
    secret = str(overrides.pop("_secret", settings.secret_key))
    now = int(datetime.now(UTC).timestamp())
    payload: dict[str, object] = {
        "sub": str(user_id),
        "role": "fan",
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + 600,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    payload.update(overrides)
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)


# ---------------------------------------------------------------------------
# Signup
# ---------------------------------------------------------------------------


async def test_signup_contract_and_session(client: AsyncClient) -> None:
    email = unique_email("signup")
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": GOOD_PASSWORD, "name": "Cricket Fan"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["token"]
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0
    user = body["user"]
    assert user["id"]
    assert uuid.UUID(user["id"])
    assert user["email"] == email
    assert user["name"] == "Cricket Fan"
    assert user["role"] == "fan"
    assert "password" not in user and "password_hash" not in user

    me = await client.get("/api/auth/me", headers=auth_header(body["token"]))
    assert me.status_code == 200
    assert me.json() == user


async def test_signup_normalizes_email_case(client: AsyncClient) -> None:
    email = unique_email("MiXeD").replace("mixed", "MiXeD")
    response = await client.post(
        "/api/auth/signup",
        json={"email": email.upper(), "password": GOOD_PASSWORD, "name": "Case Fan"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["email"] == email.lower()


async def test_duplicate_signup_is_rejected_case_insensitively(
    client: AsyncClient,
) -> None:
    email = unique_email("dupe")
    await signup(client, email=email)
    response = await client.post(
        "/api/auth/signup",
        json={"email": email.upper(), "password": OTHER_PASSWORD, "name": "Second"},
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"].lower()


async def test_signup_role_escalation_is_ignored(client: AsyncClient) -> None:
    email = unique_email("sneaky")
    body = await signup(
        client,
        email=email,
        extra={"role": "admin", "is_admin": True, "is_active": True},
    )
    assert body["user"]["role"] == "fan"
    stored = await _load_user_by_email(email)
    assert stored.role == "fan"

    forbidden = await client.get(
        "/api/admin/overview", headers=auth_header(body["token"])
    )
    assert forbidden.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "password": GOOD_PASSWORD, "name": "Fan"},
        {"email": "ok@example.com", "password": "short1", "name": "Fan"},
        {"email": "ok@example.com", "password": "alllettersonly", "name": "Fan"},
        {"email": "ok@example.com", "password": "12345678", "name": "Fan"},
        {"email": "ok@example.com", "password": GOOD_PASSWORD, "name": "A"},
        {"email": "ok@example.com", "password": GOOD_PASSWORD, "name": "  "},
        {"email": "ok@example.com", "password": GOOD_PASSWORD},
        {"email": "ok@example.com", "password": GOOD_PASSWORD, "name": "Bad\u0001Name"},
    ],
)
async def test_signup_validation_rejects_bad_input(
    client: AsyncClient, payload: dict
) -> None:
    response = await client.post("/api/auth/signup", json=payload)
    assert response.status_code == 422, response.text


async def test_password_is_argon2_hashed(client: AsyncClient) -> None:
    email = unique_email("hash")
    await signup(client, email=email, password=GOOD_PASSWORD)
    user = await _load_user_by_email(email)
    assert user.password_hash != GOOD_PASSWORD
    assert user.password_hash.startswith("$argon2")
    assert verify_password(GOOD_PASSWORD, user.password_hash)
    assert not verify_password("WrongPassword123", user.password_hash)


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


async def test_login_success_and_case_insensitive_email(client: AsyncClient) -> None:
    email = unique_email("login")
    created = await signup(client, email=email, name="Login Fan")
    response = await client.post(
        "/api/auth/login",
        json={"email": email.upper(), "password": GOOD_PASSWORD},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["id"] == created["user"]["id"]
    assert body["user"]["role"] == "fan"
    assert decode_access_token(body["token"]).user_id == uuid.UUID(
        created["user"]["id"]
    )

    me = await client.get("/api/auth/me", headers=auth_header(body["token"]))
    assert me.status_code == 200


async def test_login_wrong_password_and_unknown_email_are_indistinguishable(
    client: AsyncClient,
) -> None:
    email = unique_email("wrong")
    await signup(client, email=email)
    wrong = await client.post(
        "/api/auth/login", json={"email": email, "password": "WrongPassword9"}
    )
    unknown = await client.post(
        "/api/auth/login",
        json={"email": unique_email("ghost"), "password": GOOD_PASSWORD},
    )
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.headers.get("www-authenticate") == "Bearer"


async def test_inactive_account_cannot_login_or_use_existing_token(
    client: AsyncClient,
) -> None:
    email = unique_email("inactive")
    created = await signup(client, email=email)
    async with get_session_factory()() as session:
        user = (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one()
        user.is_active = False
        await session.commit()

    login = await client.post(
        "/api/auth/login", json={"email": email, "password": GOOD_PASSWORD}
    )
    assert login.status_code == 401
    me = await client.get("/api/auth/me", headers=auth_header(created["token"]))
    assert me.status_code == 401


# ---------------------------------------------------------------------------
# Token validation
# ---------------------------------------------------------------------------


async def test_missing_and_malformed_tokens_are_rejected(client: AsyncClient) -> None:
    missing = await client.get("/api/auth/me")
    assert missing.status_code == 401
    assert missing.headers.get("www-authenticate") == "Bearer"

    for bad in ("abc", "Bearer", "eyJhbGciOiJub25lIn0.e30."):
        response = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {bad}"}
        )
        assert response.status_code == 401, bad


async def test_expired_token_is_rejected(client: AsyncClient) -> None:
    created = await signup(client)
    user_id = uuid.UUID(created["user"]["id"])
    expired, _ = create_access_token(
        user_id=user_id, role="fan", expires_delta=timedelta(seconds=-5)
    )
    response = await client.get("/api/auth/me", headers=auth_header(expired))
    assert response.status_code == 401


async def test_forged_issuer_audience_secret_and_type_are_rejected(
    client: AsyncClient,
) -> None:
    created = await signup(client)
    user_id = uuid.UUID(created["user"]["id"])

    for overrides in (
        {"iss": "evil-issuer"},
        {"aud": "some-other-app"},
        {"type": "refresh"},
        {"_secret": "x" * 64},
        {"exp": int((datetime.now(UTC) - timedelta(seconds=10)).timestamp())},
    ):
        token = _forge_token(user_id, **overrides)
        response = await client.get("/api/auth/me", headers=auth_header(token))
        assert response.status_code == 401, overrides

    unsigned = _forge_token(user_id)
    header, payload, _signature = unsigned.split(".")
    none_token = f"{header}.{payload}."
    response = await client.get("/api/auth/me", headers=auth_header(none_token))
    assert response.status_code == 401


async def test_token_for_unknown_user_is_rejected(client: AsyncClient) -> None:
    token, _ = create_access_token(user_id=uuid.uuid4(), role="fan")
    response = await client.get("/api/auth/me", headers=auth_header(token))
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Logout / revocation
# ---------------------------------------------------------------------------


async def test_logout_revokes_only_the_presented_token(client: AsyncClient) -> None:
    email = unique_email("logout")
    first = await signup(client, email=email)
    second_login = await client.post(
        "/api/auth/login", json={"email": email, "password": GOOD_PASSWORD}
    )
    second = second_login.json()

    logout = await client.post("/api/auth/logout", headers=auth_header(first["token"]))
    assert logout.status_code == 204
    assert logout.content == b""

    revoked = await client.get("/api/auth/me", headers=auth_header(first["token"]))
    assert revoked.status_code == 401

    still_valid = await client.get("/api/auth/me", headers=auth_header(second["token"]))
    assert still_valid.status_code == 200

    again = await client.post("/api/auth/logout", headers=auth_header(first["token"]))
    assert again.status_code == 401


async def test_logout_without_token_is_rejected(client: AsyncClient) -> None:
    response = await client.post("/api/auth/logout")
    assert response.status_code == 401


async def test_role_change_is_read_from_database_not_token(client: AsyncClient) -> None:
    email = unique_email("promote")
    created = await signup(client, email=email)
    user_id = uuid.UUID(created["user"]["id"])

    # A signed token claiming admin must NOT grant admin while the DB says fan.
    spoofed_claim_token = _forge_token(user_id, role="admin")
    denied = await client.get(
        "/api/admin/overview", headers=auth_header(spoofed_claim_token)
    )
    assert denied.status_code == 403

    # Conversely, promoting the account in PostgreSQL takes effect immediately
    # even though the old token's role claim says fan.
    async with get_session_factory()() as session:
        user = await session.get(User, user_id)
        assert user is not None
        user.role = "admin"
        await session.commit()

    allowed = await client.get(
        "/api/admin/overview", headers=auth_header(created["token"])
    )
    assert allowed.status_code == 200


def test_password_policy_and_hash_helpers() -> None:
    assert hash_password("ValidPass123") != hash_password("ValidPass123")
    assert verify_password("ValidPass123", hash_password("ValidPass123"))
