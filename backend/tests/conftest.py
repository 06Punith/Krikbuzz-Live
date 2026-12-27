from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# Configure the environment BEFORE importing the application. Tests run against
# real PostgreSQL + Redis databases (isolated from the development database).
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://krikbuzz:krikbuzz_local_dev@localhost:55432/krikbuzz_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/15")

os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "integration-tests-9f3a2c7e5b1d4a6c8e0f2b3d5a7c9e1f4b6d8a0c"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["REDIS_URL"] = TEST_REDIS_URL
os.environ["CORS_ORIGINS"] = '["http://localhost:5173","http://127.0.0.1:5173"]'
os.environ["AUTH_RATE_LIMIT_ATTEMPTS"] = "10"
os.environ["AUTH_RATE_LIMIT_WINDOW_SECONDS"] = "60"
os.environ["TRUST_PROXY_HEADERS"] = "false"
os.environ["CHAT_RATE_LIMIT_MESSAGES"] = "5"
os.environ["CHAT_RATE_LIMIT_WINDOW_SECONDS"] = "10"
# Tests inject a deterministic moderation provider; never call real Gemini.
os.environ["GEMINI_API_KEY"] = ""
# Redis Pub/Sub channels are global across logical databases; use a separate
# prefix so the test suite never receives live events from the dev stack.
os.environ["REALTIME_CHANNEL_PREFIX"] = "krikbuzz-test:match"

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from asgi_lifespan import LifespanManager  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.ai.gemini_client import reset_gemini_quota_cooldowns  # noqa: E402
from app.db.redis import get_redis  # noqa: E402
from app.db.session import dispose_database, get_engine  # noqa: E402
from app.main import app  # noqa: E402


async def _ensure_test_database() -> None:
    url = make_url(TEST_DATABASE_URL)
    database = url.database or ""
    if not re.fullmatch(r"[A-Za-z0-9_]+", database):
        raise RuntimeError(f"Unsafe test database name: {database!r}")
    connection = await asyncpg.connect(
        user=url.username,
        password=url.password,
        host=url.host,
        port=url.port or 5432,
        database="postgres",
        timeout=10,
    )
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", database
        )
        if not exists:
            await connection.execute(f'CREATE DATABASE "{database}"')
    finally:
        await connection.close()


def _run_migrations() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "Alembic upgrade failed:\n" + result.stdout + "\n" + result.stderr
        )


@pytest.fixture(scope="session", autouse=True)
async def migrated_database():
    await _ensure_test_database()
    _run_migrations()
    yield
    await dispose_database()
    redis = get_redis()
    await redis.aclose()


@pytest.fixture(autouse=True)
def clean_quota_cooldowns():
    reset_gemini_quota_cooldowns()
    yield
    reset_gemini_quota_cooldowns()


@pytest.fixture(autouse=True)
async def clean_state(migrated_database):
    async with get_engine().begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE TABLE users, outbox_events, chat_messages, "
                "prediction_scores, predictions, ai_jobs, ai_commentary, "
                "innings_summaries, balls, innings, players, "
                "teams, match_cycles, matches RESTART IDENTITY CASCADE"
            )
        )
    redis = get_redis()
    await redis.flushdb()
    yield


@pytest.fixture
async def client():
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
