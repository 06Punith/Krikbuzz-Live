"""Over-prediction submission, exactly-once settlement and state queries.

All prediction state is derived from persisted rows plus the live innings
projection. Submission locks the match row (the same lock every delivery takes)
so a request racing the first delivery of an over is serialized: either the
prediction commits while the over is still upcoming, or it sees the started over
and receives a conflict.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engagement import (
    PREDICTION_BUCKETS,
    Prediction,
    PredictionScore,
)
from app.models.match import Match, MatchCycle
from app.models.scoring import Ball, Innings, OutboxEvent
from app.models.user import User
from app.schemas.engagement import (
    PredictionBucket,
    PredictionItem,
    PredictionRequest,
    PredictionStateResponse,
)

PREDICTION_HISTORY_LIMIT = 50


class PredictionMatchNotFoundError(LookupError):
    def __init__(self, match_id: str) -> None:
        super().__init__(f"Match {match_id!r} was not found")
        self.match_id = match_id


class PredictionConflictError(RuntimeError):
    """The requested prediction is locked, not upcoming, or a duplicate."""


@dataclass(frozen=True, slots=True)
class OverSettlement:
    actual_runs: int
    actual_bucket: str
    scored_predictions: int


def bucket_for_runs(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def score_for_bucket(
    predicted_bucket: str, actual_bucket: str
) -> tuple[int, bool, bool]:
    """Return ``(points, is_exact, is_correct)``.

    Exact bucket = 10, adjacent bucket = 3, otherwise 0. Correct means any
    positive score (exact or adjacent).
    """
    predicted_index = PREDICTION_BUCKETS.index(predicted_bucket)
    actual_index = PREDICTION_BUCKETS.index(actual_bucket)
    distance = abs(predicted_index - actual_index)
    if distance == 0:
        return 10, True, True
    if distance == 1:
        return 3, False, True
    return 0, False, False


def _prediction_item(
    prediction: Prediction,
    score: PredictionScore | None,
    *,
    cycle_number: int,
) -> PredictionItem:
    if score is None:
        return PredictionItem(
            id=prediction.id,
            match_id=prediction.match_id,
            cycle_id=prediction.cycle_id,
            cycle_number=cycle_number,
            innings_id=prediction.innings_id,
            innings_number=prediction.innings_number,
            over_number=prediction.over_number,
            bucket=cast(PredictionBucket, prediction.bucket),
            status="pending",
            created_at=prediction.created_at,
        )
    return PredictionItem(
        id=prediction.id,
        match_id=prediction.match_id,
        cycle_id=prediction.cycle_id,
        cycle_number=cycle_number,
        innings_id=prediction.innings_id,
        innings_number=prediction.innings_number,
        over_number=prediction.over_number,
        bucket=cast(PredictionBucket, prediction.bucket),
        status="scored",
        points=score.points,
        is_exact=score.is_exact,
        is_correct=score.is_correct,
        actual_runs=score.actual_runs,
        actual_bucket=score.actual_bucket,
        created_at=prediction.created_at,
        scored_at=score.scored_at,
    )


async def _live_cycle_and_innings(
    session: AsyncSession,
    match_id: str,
    *,
    for_update: bool = False,
) -> tuple[MatchCycle | None, Innings | None]:
    cycle_stmt = (
        select(MatchCycle)
        .where(MatchCycle.match_id == match_id, MatchCycle.status == "live")
        .order_by(MatchCycle.cycle_number.desc())
    )
    if for_update:
        cycle_stmt = cycle_stmt.with_for_update()
    cycle = await session.scalar(cycle_stmt)
    if cycle is None:
        return None, None
    innings_stmt = select(Innings).where(
        Innings.cycle_id == cycle.id, Innings.status == "in_progress"
    )
    if for_update:
        innings_stmt = innings_stmt.with_for_update()
    innings = await session.scalar(innings_stmt)
    return cycle, innings


async def compute_open_over(
    session: AsyncSession, innings: Innings | None
) -> int | None:
    """Return the next over that has not yet started, or ``None`` at match end.

    An over opens for prediction until its first delivery is persisted. Once a
    delivery exists in the current over, the following over becomes the open one.
    """
    if innings is None or innings.status != "in_progress":
        return None
    over_numbers = set(
        await session.scalars(
            select(Ball.over_number).where(Ball.innings_id == innings.id).distinct()
        )
    )
    current_over = innings.legal_balls // 6 + 1
    open_over = current_over + 1 if current_over in over_numbers else current_over
    return open_over if 1 <= open_over <= 20 else None


async def get_prediction_state(
    session: AsyncSession,
    match_id: str,
    user: User,
) -> PredictionStateResponse:
    match = await session.get(Match, match_id)
    if match is None:
        raise PredictionMatchNotFoundError(match_id)
    cycle, innings = await _live_cycle_and_innings(session, match_id)
    total_points = int(
        await session.scalar(
            select(func.coalesce(func.sum(PredictionScore.points), 0)).where(
                PredictionScore.match_id == match_id,
                PredictionScore.user_id == user.id,
            )
        )
        or 0
    )
    if cycle is None:
        return PredictionStateResponse(match_id=match_id, total_points=total_points)

    open_over = await compute_open_over(session, innings)
    my_prediction: PredictionItem | None = None
    last_settled: PredictionItem | None = None
    history: list[PredictionItem] = []

    if innings is not None and open_over is not None:
        row = (
            await session.execute(
                select(Prediction, PredictionScore)
                .outerjoin(
                    PredictionScore,
                    PredictionScore.prediction_id == Prediction.id,
                )
                .where(
                    Prediction.user_id == user.id,
                    Prediction.match_id == match_id,
                    Prediction.cycle_id == cycle.id,
                    Prediction.innings_number == innings.innings_number,
                    Prediction.over_number == open_over,
                )
            )
        ).first()
        if row is not None:
            my_prediction = _prediction_item(
                row[0], row[1], cycle_number=cycle.cycle_number
            )

    history_rows = (
        await session.execute(
            select(Prediction, PredictionScore)
            .outerjoin(PredictionScore, PredictionScore.prediction_id == Prediction.id)
            .where(
                Prediction.user_id == user.id,
                Prediction.match_id == match_id,
                Prediction.cycle_id == cycle.id,
            )
            .order_by(Prediction.created_at.desc(), Prediction.id.desc())
            .limit(PREDICTION_HISTORY_LIMIT)
        )
    ).all()
    history = [
        _prediction_item(prediction, score, cycle_number=cycle.cycle_number)
        for prediction, score in history_rows
    ]

    settled = next((item for item in history if item.status == "scored"), None)
    if settled is not None:
        last_settled = settled

    if open_over is None:
        state = "unavailable"
    elif my_prediction is not None:
        state = "submitted"
    else:
        state = "open"
    return PredictionStateResponse(
        match_id=match_id,
        cycle_id=cycle.id,
        cycle_number=cycle.cycle_number,
        innings_id=innings.id if innings is not None else None,
        innings_number=innings.innings_number if innings is not None else None,
        open_over=open_over,
        open_over_state=state,
        my_prediction=my_prediction,
        last_settled=last_settled,
        history=history,
        total_points=total_points,
    )


async def submit_prediction(
    session: AsyncSession,
    match_id: str,
    user: User,
    data: PredictionRequest,
) -> PredictionItem:
    # Match row lock serializes this submission against delivery writers (which
    # lock the same row before scoring a ball) and against duplicate submissions.
    match = await session.scalar(
        select(Match).where(Match.id == match_id).with_for_update()
    )
    if match is None:
        raise PredictionMatchNotFoundError(match_id)
    cycle, innings = await _live_cycle_and_innings(session, match_id, for_update=True)
    if cycle is None or innings is None:
        raise PredictionConflictError(
            "This match has no live play available to predict."
        )

    if data.innings != innings.innings_number:
        if data.innings < innings.innings_number:
            raise PredictionConflictError(
                f"Innings {data.innings} has already ended; predictions are closed."
            )
        raise PredictionConflictError(f"Innings {data.innings} has not started yet.")

    open_over = await compute_open_over(session, innings)
    if open_over is None or data.over < open_over:
        raise PredictionConflictError(
            f"Over {data.over} has already started; predictions are locked."
        )
    if data.over > open_over:
        raise PredictionConflictError(
            f"Only the next upcoming over (over {open_over}) can be predicted."
        )

    existing = await session.scalar(
        select(Prediction.id).where(
            Prediction.user_id == user.id,
            Prediction.match_id == match_id,
            Prediction.cycle_id == cycle.id,
            Prediction.innings_number == innings.innings_number,
            Prediction.over_number == data.over,
        )
    )
    if existing is not None:
        raise PredictionConflictError(
            f"You have already submitted a prediction for over {data.over}."
        )

    prediction = Prediction(
        user_id=user.id,
        match_id=match_id,
        cycle_id=cycle.id,
        innings_id=innings.id,
        innings_number=innings.innings_number,
        over_number=data.over,
        bucket=data.bucket,
    )
    try:
        async with session.begin_nested():
            session.add(prediction)
            await session.flush()
    except IntegrityError as exc:
        raise PredictionConflictError(
            f"You have already submitted a prediction for over {data.over}."
        ) from exc
    await session.refresh(prediction)
    return _prediction_item(prediction, None, cycle_number=cycle.cycle_number)


def add_leaderboard_event(
    session: AsyncSession,
    *,
    match_id: str,
    cycle_id: uuid.UUID,
) -> None:
    session.add(
        OutboxEvent(
            match_id=match_id,
            cycle_id=cycle_id,
            event_type="leaderboard",
            payload={"type": "leaderboard", "match_id": match_id},
        )
    )


async def settle_over(
    session: AsyncSession,
    *,
    match_id: str,
    cycle_id: uuid.UUID,
    innings_id: uuid.UUID,
    innings_number: int,
    over_number: int,
    actual_runs: int,
) -> OverSettlement:
    """Score all unscored predictions for one completed over exactly once."""
    actual_bucket = bucket_for_runs(actual_runs)
    unscored = list(
        await session.scalars(
            select(Prediction)
            .outerjoin(
                PredictionScore,
                PredictionScore.prediction_id == Prediction.id,
            )
            .where(
                Prediction.match_id == match_id,
                Prediction.cycle_id == cycle_id,
                Prediction.innings_id == innings_id,
                Prediction.innings_number == innings_number,
                Prediction.over_number == over_number,
                PredictionScore.id.is_(None),
            )
            .order_by(Prediction.created_at, Prediction.id)
        )
    )
    settled_at = datetime.now(UTC)
    for prediction in unscored:
        points, is_exact, is_correct = score_for_bucket(
            prediction.bucket, actual_bucket
        )
        session.add(
            PredictionScore(
                prediction_id=prediction.id,
                user_id=prediction.user_id,
                match_id=prediction.match_id,
                cycle_id=prediction.cycle_id,
                innings_id=prediction.innings_id,
                innings_number=prediction.innings_number,
                over_number=prediction.over_number,
                predicted_bucket=prediction.bucket,
                actual_runs=actual_runs,
                actual_bucket=actual_bucket,
                points=points,
                is_exact=is_exact,
                is_correct=is_correct,
                scored_at=settled_at,
            )
        )
        prediction.settled_at = settled_at
    await session.flush()
    return OverSettlement(
        actual_runs=actual_runs,
        actual_bucket=actual_bucket,
        scored_predictions=len(unscored),
    )


async def _over_completion_stats(
    session: AsyncSession,
    innings: Innings,
    over_number: int,
) -> tuple[int, int, int]:
    """Return ``(legal_balls, total_balls, total_runs)`` for an innings over."""
    rows = (
        await session.execute(
            select(Ball.is_legal, Ball.total_runs).where(
                Ball.innings_id == innings.id,
                Ball.over_number == over_number,
            )
        )
    ).all()
    legal_balls = sum(1 for is_legal, _ in rows if is_legal)
    total_runs = sum(int(runs) for _, runs in rows)
    return legal_balls, len(rows), total_runs


async def _pending_prediction_groups(
    session: AsyncSession, match_id: str
) -> list[tuple[uuid.UUID, uuid.UUID, int, int]]:
    rows = (
        await session.execute(
            select(
                Prediction.cycle_id,
                Prediction.innings_id,
                Prediction.innings_number,
                Prediction.over_number,
            )
            .where(Prediction.match_id == match_id, Prediction.settled_at.is_(None))
            .group_by(
                Prediction.cycle_id,
                Prediction.innings_id,
                Prediction.innings_number,
                Prediction.over_number,
            )
            .order_by(
                Prediction.innings_number,
                Prediction.over_number,
                Prediction.innings_id,
            )
        )
    ).all()
    return [
        (cycle_id, innings_id, int(innings_number), int(over_number))
        for cycle_id, innings_id, innings_number, over_number in rows
    ]


async def _completed_pending_groups(
    session: AsyncSession, match_id: str
) -> list[tuple[uuid.UUID, uuid.UUID, int, int, int]]:
    """Pending groups whose over already completed, with actual runs."""
    completed: list[tuple[uuid.UUID, uuid.UUID, int, int, int]] = []
    for (
        cycle_id,
        innings_id,
        innings_number,
        over_number,
    ) in await _pending_prediction_groups(session, match_id):
        innings = await session.get(Innings, innings_id)
        if innings is None:
            continue
        legal_balls, total_balls, total_runs = await _over_completion_stats(
            session, innings, over_number
        )
        # A regular over completes on its sixth legal ball. A terminal partial
        # over completes when the innings ends after at least one delivery in
        # that over; an over that was never bowled is not settled.
        complete = legal_balls >= 6 or (
            innings.status == "completed" and total_balls > 0
        )
        if complete:
            completed.append(
                (cycle_id, innings_id, innings_number, over_number, total_runs)
            )
    return completed


async def reconcile_unsettled_predictions(
    session: AsyncSession,
    match_id: str,
) -> int:
    """Settle predictions for completed overs that somehow missed settlement.

    Normal delivery writes settle in the same transaction, so this is a safety
    net for interrupted/legacy data and the simulator resume path. Idempotent:
    already-scored predictions are skipped by the outer join + unique indexes.

    A match row lock is only taken when there is actual work, so read routes do
    not block delivery writers while a normal current-over prediction is simply
    pending its over's completion.
    """
    if not await _completed_pending_groups(session, match_id):
        return 0

    # Serialize with delivery writers and other reconcilers before mutating
    # scores/outbox rows, then re-check under the lock.
    match = await session.scalar(
        select(Match).where(Match.id == match_id).with_for_update()
    )
    if match is None:
        return 0

    groups = await _completed_pending_groups(session, match_id)
    total_scored = 0
    for cycle_id, innings_id, innings_number, over_number, total_runs in groups:
        settlement = await settle_over(
            session,
            match_id=match_id,
            cycle_id=cycle_id,
            innings_id=innings_id,
            innings_number=innings_number,
            over_number=over_number,
            actual_runs=total_runs,
        )
        if settlement.scored_predictions > 0:
            add_leaderboard_event(session, match_id=match_id, cycle_id=cycle_id)
            total_scored += settlement.scored_predictions
    await session.flush()
    return total_scored
