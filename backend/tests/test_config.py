"""Unit tests for deployment-oriented configuration handling."""

from __future__ import annotations

import pytest

from app.core.config import Settings, normalize_async_database_url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "postgres://user:pass@host:5432/db",
            "postgresql+asyncpg://user:pass@host:5432/db",
        ),
        (
            "postgresql://user:pass@host:5432/db",
            "postgresql+asyncpg://user:pass@host:5432/db",
        ),
        (
            "postgresql+asyncpg://user:pass@host:5432/db",
            "postgresql+asyncpg://user:pass@host:5432/db",
        ),
    ],
)
def test_database_url_is_normalized_for_asyncpg(raw: str, expected: str) -> None:
    assert normalize_async_database_url(raw) == expected
    assert Settings(database_url=raw).database_url == expected
