from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.db.session import get_db
from app.models.user import User
from app.schemas.matches import (
    BallListResponse,
    MatchDetail,
    MatchListItem,
    MatchScorecard,
    MatchStats,
    SimulateRequest,
    SimulateResponse,
)
from app.services import match_queries
from app.services.cricket_engine import ScoringError
from app.services.match_queries import CycleNotFoundError
from app.services.scoring_service import (
    MatchNotFoundError,
    generate_delivery,
)
from app.simulator.outcomes import DemoOutcomeGenerator

router = APIRouter(prefix="/matches", tags=["matches"])


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=str(exc),
    )


@router.get(
    "",
    response_model=list[MatchListItem],
    summary="List matches",
)
async def list_matches(
    session: AsyncSession = Depends(get_db),
) -> list[MatchListItem]:
    return await match_queries.list_matches(session)


@router.get(
    "/{match_id}",
    response_model=MatchDetail,
    summary="Get match summary",
)
async def get_match(
    match_id: str,
    session: AsyncSession = Depends(get_db),
) -> MatchDetail:
    try:
        return await match_queries.get_match_detail(session, match_id)
    except MatchNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get(
    "/{match_id}/balls",
    response_model=BallListResponse,
    summary="Persisted ball history in ascending seq order",
)
async def get_match_balls(
    match_id: str,
    since: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> BallListResponse:
    try:
        return await match_queries.list_balls(session, match_id, since=since)
    except MatchNotFoundError as exc:
        raise _not_found(exc) from exc


@router.get(
    "/{match_id}/scorecard",
    response_model=MatchScorecard,
    summary="Scorecard replayed from persisted deliveries",
)
async def get_match_scorecard(
    match_id: str,
    cycle: int | None = Query(default=None, ge=1),
    session: AsyncSession = Depends(get_db),
) -> MatchScorecard:
    try:
        return await match_queries.get_scorecard(session, match_id, cycle_number=cycle)
    except (MatchNotFoundError, CycleNotFoundError) as exc:
        raise _not_found(exc) from exc


@router.get(
    "/{match_id}/stats",
    response_model=MatchStats,
    summary="Match statistics for the current or requested cycle",
)
async def get_match_stats(
    match_id: str,
    cycle: int | None = Query(default=None, ge=1),
    session: AsyncSession = Depends(get_db),
) -> MatchStats:
    try:
        return await match_queries.get_stats(session, match_id, cycle_number=cycle)
    except (MatchNotFoundError, CycleNotFoundError) as exc:
        raise _not_found(exc) from exc


@router.post(
    "/{match_id}/simulate",
    response_model=SimulateResponse,
    summary="Persist simulated deliveries (admin only)",
)
async def simulate_match(
    match_id: str,
    payload: SimulateRequest | None = None,
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> SimulateResponse:
    count = payload.count if payload is not None else 1
    chooser = DemoOutcomeGenerator()
    last_seq: int | None = None
    for _ in range(count):
        try:
            recorded = await generate_delivery(session, match_id, chooser.choose)
        except MatchNotFoundError as exc:
            await session.rollback()
            raise _not_found(exc) from exc
        except ScoringError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        await session.commit()
        last_seq = recorded.seq
    try:
        detail = await match_queries.get_match_detail(session, match_id)
    except MatchNotFoundError as exc:
        raise _not_found(exc) from exc
    return SimulateResponse(
        match_id=match_id,
        deliveries=count,
        last_seq=last_seq,
        match=detail,
    )
