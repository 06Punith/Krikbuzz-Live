#!/usr/bin/env python3
"""Create or update a Krikbuzz Live administrator from environment variables.

Usage (from the repository root):
    $env:ADMIN_EMAIL = "admin@example.com"
    $env:ADMIN_PASSWORD = "<a long unique password>"
    $env:ADMIN_NAME = "Match Administrator"   # optional
    python scripts/seed_admin.py

The command is idempotent: running it again rotates the password and keeps the
account as an active administrator. Credentials are never printed or logged.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from email_validator import EmailNotValidError, validate_email  # noqa: E402
from sqlalchemy import func  # noqa: E402
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password, password_policy_error  # noqa: E402
from app.models.user import User  # noqa: E402

MIN_ADMIN_PASSWORD_LENGTH = 12


class SeedConfigError(Exception):
    """Raised when required administrator bootstrap configuration is invalid."""


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SeedConfigError(f"{name} must be set in the environment.")
    return value


def _validated_inputs() -> tuple[str, str, str]:
    raw_email = _require_env("ADMIN_EMAIL")
    password = _require_env("ADMIN_PASSWORD")
    name = (
        os.environ.get("ADMIN_NAME", "Match Administrator").strip()
        or "Match Administrator"
    )

    try:
        email = validate_email(raw_email, check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise SeedConfigError(
            f"ADMIN_EMAIL is not a valid email address: {exc}"
        ) from exc

    if not 2 <= len(name) <= 80:
        raise SeedConfigError("ADMIN_NAME must be between 2 and 80 characters.")
    if any(ord(char) < 32 for char in name):
        raise SeedConfigError("ADMIN_NAME contains control characters.")

    problem = password_policy_error(password)
    if problem:
        raise SeedConfigError(f"ADMIN_PASSWORD rejected: {problem}")
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise SeedConfigError(
            f"ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters."
        )
    return email, password, name


async def seed_admin() -> str:
    email, password, name = _validated_inputs()
    database_url = os.environ.get("DATABASE_URL") or get_settings().database_url
    engine = create_async_engine(database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        # Atomic upsert on the unique email index: safe if two operators run the
        # seed command concurrently.
        statement = pg_insert(User).values(
            id=uuid.uuid4(),
            email=email,
            name=name,
            password_hash=hash_password(password),
            role="admin",
            is_active=True,
        )
        statement = statement.on_conflict_do_update(
            index_elements=["email"],
            set_={
                "name": name,
                "password_hash": statement.excluded.password_hash,
                "role": "admin",
                "is_active": True,
                "updated_at": func.now(),
            },
        )
        async with factory() as session:
            await session.execute(statement)
            await session.commit()
    finally:
        await engine.dispose()
    return email


def main() -> int:
    try:
        email = asyncio.run(seed_admin())
    except SeedConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            f"Administrator seed failed ({type(exc).__name__}). "
            "Check DATABASE_URL and that migrations have been applied.",
            file=sys.stderr,
        )
        return 1
    print(f"Administrator ready: {email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
