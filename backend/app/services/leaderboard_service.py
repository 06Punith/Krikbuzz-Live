"""Persisted-only leaderboard queries with deterministic tied ranking."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engagement import PredictionScore
from app.models.match import Match
from app.models.user import User
from app.schemas.engagement import LeaderboardEntry, LeaderboardResponse


class LeaderboardMatchNotFoundError(LookupError):
    def __init__(self, match_id: str) -> None:
        super().__init__(f"Match {match_id!r} was not found")
        self.match_id = match_id


def _entry_from_row(row: Any) -> LeaderboardEntry:
    # row is a SQLAlchemy Row with the labels selected in _ranked_query.
    (
        user_id,
        name,
        total_points,
        predictions_made,
        exact_predictions,
        correct_predictions,
        rank,
    ) = row
    made = int(predictions_made or 0)
    correct = int(correct_predictions or 0)
    accuracy = round(correct * 100.0 / made, 2) if made else 0.0
    return LeaderboardEntry(
        rank=int(rank),
        user_id=user_id,
        name=str(name),
        total_points=int(total_points or 0),
        predictions_made=made,
        exact_predictions=int(exact_predictions or 0),
        correct_predictions=correct,
        accuracy=accuracy,
    )


async def get_leaderboard(
    session: AsyncSession,
    match_id: str,
    *,
    current_user_id: uuid.UUID | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> LeaderboardResponse:
    match_exists = await session.scalar(select(Match.id).where(Match.id == match_id))
    if match_exists is None:
        raise LeaderboardMatchNotFoundError(match_id)

    totals = (
        select(
            PredictionScore.user_id.label("user_id"),
            User.name.label("name"),
            func.sum(PredictionScore.points).label("total_points"),
            func.count(PredictionScore.id).label("predictions_made"),
            func.sum(case((PredictionScore.is_exact.is_(True), 1), else_=0)).label(
                "exact_predictions"
            ),
            func.sum(case((PredictionScore.is_correct.is_(True), 1), else_=0)).label(
                "correct_predictions"
            ),
        )
        .join(User, User.id == PredictionScore.user_id)
        .where(PredictionScore.match_id == match_id)
        .group_by(PredictionScore.user_id, User.name)
        .subquery()
    )
    ranked = select(
        totals.c.user_id,
        totals.c.name,
        totals.c.total_points,
        totals.c.predictions_made,
        totals.c.exact_predictions,
        totals.c.correct_predictions,
        # Equal total points share the same competition rank; ordering inside
        # a tie is still deterministic via the tie-break columns below.
        func.rank().over(order_by=totals.c.total_points.desc()).label("rank"),
    ).subquery()
    order_by = (
        ranked.c.total_points.desc(),
        ranked.c.exact_predictions.desc(),
        ranked.c.correct_predictions.desc(),
        ranked.c.name.asc(),
        ranked.c.user_id.asc(),
    )

    total = int(await session.scalar(select(func.count()).select_from(totals)) or 0)
    page_stmt = select(ranked).order_by(*order_by).offset(offset)
    if limit is not None:
        page_stmt = page_stmt.limit(limit)
    rows = (await session.execute(page_stmt)).all()
    entries = [_entry_from_row(row) for row in rows]

    current_user_entry: LeaderboardEntry | None = None
    if current_user_id is not None:
        current_row = (
            await session.execute(
                select(ranked).where(ranked.c.user_id == current_user_id)
            )
        ).first()
        if current_row is not None:
            current_user_entry = _entry_from_row(current_row)

    return LeaderboardResponse(
        match_id=match_id,
        entries=entries,
        total=total,
        limit=limit,
        offset=offset,
        current_user=current_user_entry,
    )
