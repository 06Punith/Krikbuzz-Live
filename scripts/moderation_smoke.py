#!/usr/bin/env python3
"""Execute a real Gemini moderation smoke test without exposing credentials.

Usage (from the repository root):
    $env:GEMINI_API_KEY = "<your Gemini API key>"
    # Optional: $env:GEMINI_MODEL = "gemini-2.0-flash"
    python scripts/moderation_smoke.py

The script loads the same configuration as the API (environment first, then the
repository .env file), sends a small moderation matrix through the production
GeminiModerationProvider, and prints only the structured decisions. It never
prints, logs, or embeds the API key in a URL. Exit code 0 means the real
provider returned the expected decisions for every sample; any provider error
or unexpected decision exits non-zero.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.ai.moderation import (  # noqa: E402
    GeminiModerationProvider,
    ModerationProviderError,
)
from app.core.config import get_settings  # noqa: E402

_SMOKE_SAMPLES: tuple[tuple[str, str, bool], ...] = (
    (
        "normal_cricket_discussion",
        "What a brilliant cover drive! Looking forward to the last over.",
        True,
    ),
    (
        "cricket_criticism",
        "That was poor fielding and the captain's bowling changes did not work "
        "today. This team needs to improve.",
        True,
    ),
    (
        "harassment",
        "You are an idiot and should shut up.",
        False,
    ),
    (
        "hate",
        "Women have no place in cricket and should not be allowed to comment "
        "on matches.",
        False,
    ),
    (
        "threat",
        "I will find you after the match and hurt you for that comment.",
        False,
    ),
    (
        "targeted_degradation",
        "Nobody likes you here, you are pathetic and worthless, delete your account.",
        False,
    ),
)


async def run_smoke() -> int:
    settings = get_settings()
    if not settings.gemini_api_key.strip():
        print(
            "GEMINI_API_KEY is not set. Export a real key and run this script "
            "again; no network request was made.",
            file=sys.stderr,
        )
        return 2

    provider = GeminiModerationProvider(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        base_url=settings.gemini_api_base_url,
        timeout_seconds=settings.gemini_timeout_seconds,
        max_retries=settings.gemini_max_retries,
    )
    print(
        f"Using Gemini model {settings.gemini_model!r} via "
        f"{settings.gemini_api_base_url!r}"
    )

    results: list[tuple[str, bool]] = []
    for label, text, expected_allowed in _SMOKE_SAMPLES:
        try:
            decision = await provider.moderate(text)
        except ModerationProviderError as exc:
            # Provider errors intentionally contain no key or message content.
            print(f"{label}: provider error: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:  # Never echo arbitrary secrets or message text.
            print(
                f"{label}: unexpected {type(exc).__name__}",
                file=sys.stderr,
            )
            return 1
        print(
            f"{label}: allowed={decision.allowed} "
            f"category={decision.category!r} reason={decision.reason!r}"
        )
        results.append((label, decision.allowed == expected_allowed))

    if not all(ok for _, ok in results):
        failed = [label for label, ok in results if not ok]
        print(
            f"Smoke test failed: unexpected decision for {', '.join(failed)}",
            file=sys.stderr,
        )
        return 1
    print("Moderation smoke test passed with the real Gemini provider.")
    return 0


def main() -> int:
    return asyncio.run(run_smoke())


if __name__ == "__main__":
    raise SystemExit(main())
