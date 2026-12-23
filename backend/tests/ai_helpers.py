"""Deterministic grounded-AI test doubles and fixtures (Phase 5).

The production app always uses the real Gemini provider; these helpers are
injected by tests only. No network call is ever made from the test suite.
"""

from __future__ import annotations

import inspect
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select

from app.ai.grounded import GroundedProvider, get_grounded_provider
from app.core.config import get_settings
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.main import app
from app.models.ai import AiCommentary, AiJob, InningsSummary
from app.models.scoring import OutboxEvent
from app.workers.ai_worker import AiWorker


def _default_commentary(facts: dict[str, Any]) -> str:
    ball = facts["ball"]
    score = facts["score"]
    return (
        f"{ball['batter']} faced {ball['bowler']} for {ball['total_runs']} run(s); "
        f"{score['batting_team']} are {score['total_runs']}/{score['wickets']} "
        f"after {score['overs']} overs."
    )


def _default_summary(facts: dict[str, Any]) -> list[str]:
    innings = facts["innings"]
    top = facts.get("top_scorer")
    best = facts.get("best_bowler")
    first = (
        f"{innings['batting_team']} made {innings['total_runs']}/"
        f"{innings['wickets']} in {innings['overs']} overs."
    )
    if top:
        second = (
            f"{top['name']} top-scored with {top['runs']} runs from "
            f"{top['balls_faced']} balls."
        )
    else:
        second = (
            f"{innings['batting_team']} scored {innings['total_runs']} runs "
            f"and hit {innings['fours']} fours."
        )
    result = facts.get("result_summary")
    if result:
        third = f"Result: {result}."
    elif best:
        third = (
            f"{best['name']} took {best['wickets']} wickets for "
            f"{best['runs_conceded']} runs."
        )
    else:
        third = f"Extras added {facts['extras']['total']} runs."
    return [first, second, third]


def _default_ask(facts: dict[str, Any], question: str) -> str:
    innings = facts.get("innings")
    if not innings:
        return "There is no live match data yet."
    return (
        f"{innings['batting_team']} are {innings['total_runs']}/"
        f"{innings['wickets']} after {innings['overs']} overs at "
        f"{innings['run_rate']} runs per over."
    )


def _invoke(
    handler: Callable[..., Any] | None,
    default: Callable[..., Any],
    *args: Any,
) -> Any:
    if handler is None:
        return default(*args)
    result = handler(*args)
    if isinstance(result, BaseException):
        raise result
    return result


class ScriptedGroundedProvider:
    """Deterministic grounded provider test double."""

    def __init__(
        self,
        *,
        commentary: Callable[[dict[str, Any]], Any] | None = None,
        summary: Callable[[dict[str, Any]], Any] | None = None,
        ask: Callable[[dict[str, Any], str], Any] | None = None,
        model: str | None = "scripted-gemini",
    ) -> None:
        self._commentary = commentary
        self._summary = summary
        self._ask = ask
        if model is not None:
            self.model = model
        self.commentary_calls: list[dict[str, Any]] = []
        self.summary_calls: list[dict[str, Any]] = []
        self.ask_calls: list[tuple[dict[str, Any], str]] = []

    async def commentary(self, facts: dict[str, Any]) -> Any:
        self.commentary_calls.append(facts)
        result = _invoke(self._commentary, _default_commentary, facts)
        return await result if inspect.isawaitable(result) else result

    async def summary(self, facts: dict[str, Any]) -> Any:
        self.summary_calls.append(facts)
        result = _invoke(self._summary, _default_summary, facts)
        return await result if inspect.isawaitable(result) else result

    async def ask(self, facts: dict[str, Any], question: str) -> Any:
        self.ask_calls.append((facts, question))
        result = _invoke(self._ask, _default_ask, facts, question)
        return await result if inspect.isawaitable(result) else result


@contextmanager
def grounded_provider(provider: GroundedProvider) -> Iterator[None]:
    """Override the FastAPI grounded provider dependency for one test."""
    previous = app.dependency_overrides.get(get_grounded_provider)
    app.dependency_overrides[get_grounded_provider] = lambda: provider
    try:
        yield
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_grounded_provider, None)
        else:
            app.dependency_overrides[get_grounded_provider] = previous


def make_worker(provider: GroundedProvider, **settings_overrides: Any) -> AiWorker:
    values: dict[str, Any] = {
        "ai_worker_poll_interval_seconds": 0.01,
        "ai_worker_lease_seconds": 30.0,
        "ai_worker_retry_seconds": 0.01,
        "ai_worker_max_attempts": 3,
    }
    values.update(settings_overrides)
    settings = get_settings().model_copy(update=values)
    return AiWorker(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=settings,
        provider_factory=lambda: provider,
    )


async def process_all_jobs(worker: AiWorker, *, limit: int = 500) -> int:
    processed = 0
    while processed < limit and await worker.process_next():
        processed += 1
    return processed


async def load_jobs() -> list[AiJob]:
    async with get_session_factory()() as session:
        rows = list(await session.scalars(select(AiJob).order_by(AiJob.id)))
        session.expunge_all()
        return rows


async def load_commentary() -> list[AiCommentary]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(AiCommentary).order_by(AiCommentary.seq, AiCommentary.id)
            )
        )
        session.expunge_all()
        return rows


async def load_summaries() -> list[InningsSummary]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(InningsSummary).order_by(
                    InningsSummary.created_at, InningsSummary.id
                )
            )
        )
        session.expunge_all()
        return rows


async def load_ai_outbox(event_type: str | None = None) -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        query = (
            select(OutboxEvent)
            .where(
                OutboxEvent.event_type.in_(["commentary", "innings_summary"])
                if event_type is None
                else OutboxEvent.event_type == event_type
            )
            .order_by(OutboxEvent.id)
        )
        rows = list(await session.scalars(query))
        session.expunge_all()
        return rows


def ball_id_from_job(job: AiJob) -> uuid.UUID:
    assert job.ball_id is not None
    return job.ball_id
