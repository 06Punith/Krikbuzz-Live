from __future__ import annotations

import os
import subprocess
import sys

from httpx import AsyncClient

from app.db.session import get_session_factory
from app.models.user import User
from tests.conftest import REPO_ROOT, TEST_DATABASE_URL
from tests.helpers import auth_header, load_user_by_email

SCRIPT = REPO_ROOT / "scripts" / "seed_admin.py"
SEED_PASSWORD = "SeedAdminPass123!"
NEW_SEED_PASSWORD = "RotatedAdminPass456!"


def _run_seed(**overrides: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    for key in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "ADMIN_NAME"):
        env.pop(key, None)
    env.update(overrides)
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


async def test_seed_admin_creates_working_admin_without_leaking_password(
    client: AsyncClient,
) -> None:
    email = "seed-admin@example.com"
    result = _run_seed(
        ADMIN_EMAIL=email,
        ADMIN_PASSWORD=SEED_PASSWORD,
        ADMIN_NAME="Seed Admin",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert SEED_PASSWORD not in result.stdout
    assert SEED_PASSWORD not in result.stderr

    user = await load_user_by_email(email)
    assert user.role == "admin"
    assert user.is_active is True
    assert user.name == "Seed Admin"
    assert user.password_hash != SEED_PASSWORD and user.password_hash.startswith(
        "$argon2"
    )

    login = await client.post(
        "/api/auth/login", json={"email": email, "password": SEED_PASSWORD}
    )
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "admin"
    overview = await client.get(
        "/api/admin/overview", headers=auth_header(login.json()["token"])
    )
    assert overview.status_code == 200


async def test_seed_admin_is_idempotent_and_rotates_password(
    client: AsyncClient,
) -> None:
    email = "rotate-admin@example.com"
    first = _run_seed(ADMIN_EMAIL=email, ADMIN_PASSWORD=SEED_PASSWORD)
    assert first.returncode == 0, first.stderr
    second = _run_seed(ADMIN_EMAIL=email, ADMIN_PASSWORD=NEW_SEED_PASSWORD)
    assert second.returncode == 0, second.stderr

    old_login = await client.post(
        "/api/auth/login", json={"email": email, "password": SEED_PASSWORD}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/auth/login", json={"email": email, "password": NEW_SEED_PASSWORD}
    )
    assert new_login.status_code == 200
    assert new_login.json()["user"]["role"] == "admin"

    async with get_session_factory()() as session:
        from sqlalchemy import func, select

        count = await session.scalar(
            select(func.count()).select_from(User).where(User.email == email)
        )
        assert count == 1


async def test_seed_admin_rejects_missing_or_weak_configuration() -> None:
    missing = _run_seed(ADMIN_EMAIL="nope@example.com")
    assert missing.returncode != 0
    assert "ADMIN_PASSWORD" in missing.stderr

    weak = _run_seed(
        ADMIN_EMAIL="weak@example.com",
        ADMIN_PASSWORD="short1",
    )
    assert weak.returncode != 0
    assert "ADMIN_PASSWORD" in weak.stderr

    short = _run_seed(
        ADMIN_EMAIL="short@example.com",
        ADMIN_PASSWORD="Abcdefg123",  # 10 chars: under admin minimum of 12
    )
    assert short.returncode != 0
    assert "12 characters" in short.stderr

    async with get_session_factory()() as session:
        from sqlalchemy import func, select

        count = await session.scalar(select(func.count()).select_from(User))
        assert count == 0
