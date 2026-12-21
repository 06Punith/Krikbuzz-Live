"""Test helpers: credential factories and API convenience functions."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models.user import User

GOOD_PASSWORD = "Boundary4Six!"
OTHER_PASSWORD = "Yorker9Stumps!"


def unique_email(prefix: str = "fan") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


async def create_user_direct(
    *,
    email: str | None = None,
    password: str = GOOD_PASSWORD,
    name: str = "Direct User",
    role: str = "fan",
    is_active: bool = True,
) -> User:
    """Insert an account directly, used to arrange admin fixtures in tests."""
    user = User(
        email=(email or unique_email(role)).lower(),
        name=name,
        password_hash=hash_password(password),
        role=role,
        is_active=is_active,
    )
    async with get_session_factory()() as session:
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user


async def load_user_by_email(email: str) -> User:
    async with get_session_factory()() as session:
        result = await session.execute(select(User).where(User.email == email.lower()))
        return result.scalar_one()


async def signup(
    client: AsyncClient,
    *,
    email: str | None = None,
    password: str = GOOD_PASSWORD,
    name: str = "Cricket Fan",
    extra: dict | None = None,
) -> dict:
    payload = {"email": email or unique_email(), "password": password, "name": name}
    if extra:
        payload.update(extra)
    response = await client.post("/api/auth/signup", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
