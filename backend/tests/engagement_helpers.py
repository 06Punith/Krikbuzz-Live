"""Shared helpers for Phase 4 prediction, leaderboard and chat tests."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app.ai.moderation import (
    ModerationDecision,
    ModerationProvider,
    get_moderation_provider,
)
from app.main import app
from app.models.user import User
from app.services.auth_service import issue_access_token
from tests.helpers import auth_header, create_user_direct, unique_email

ALLOW_DECISION = ModerationDecision(
    allowed=True,
    category="cricket",
    reason="Normal cricket discussion.",
)
REJECT_DECISION = ModerationDecision(
    allowed=False,
    category="abuse",
    reason="Abusive language is not allowed.",
)


class ScriptedModerationProvider:
    """Deterministic test double; never used by the production app."""

    def __init__(
        self,
        handler: Callable[[str], ModerationDecision | BaseException] | None = None,
    ) -> None:
        self.handler = handler
        self.calls: list[str] = []

    async def moderate(self, text: str) -> ModerationDecision:
        self.calls.append(text)
        if self.handler is None:
            return ALLOW_DECISION
        result = self.handler(text)
        if isinstance(result, BaseException):
            raise result
        return result


@contextmanager
def moderation_provider(provider: ModerationProvider) -> Iterator[None]:
    """Override the FastAPI moderation dependency for one test."""
    previous = app.dependency_overrides.get(get_moderation_provider)
    app.dependency_overrides[get_moderation_provider] = lambda: provider
    try:
        yield
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_moderation_provider, None)
        else:
            app.dependency_overrides[get_moderation_provider] = previous


async def make_fan(
    *,
    name: str = "Cricket Fan",
    email: str | None = None,
) -> tuple[User, dict[str, str]]:
    """Create an active fan directly and return the row plus bearer header."""
    user = await create_user_direct(
        email=email or unique_email("fan"),
        name=name,
    )
    token, _ = issue_access_token(user)
    return user, auth_header(token)
