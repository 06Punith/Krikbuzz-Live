"""Grounded AI commentary, innings summaries and Ask-the-Match endpoints."""

from __future__ import annotations

import logging
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.grounded import GroundedProvider, get_grounded_provider
from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.rate_limit import RateLimiterUnavailable, enforce_rate_limit
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.schemas.ai import (
    AiProvider,
    AskRequest,
    AskResponse,
    CommentaryResponse,
    InningsSummaryResponse,
)
from app.services import ai_service
from app.services.scoring_service import MatchNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/matches", tags=["ai"])

_MAX_SEQ = 2**63 - 1


@router.get(
    "/{match_id}/commentary",
    response_model=CommentaryResponse,
    summary="Persisted grounded ball-by-ball commentary (ascending by seq)",
)
async def get_commentary(
    match_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    after_seq: int | None = Query(default=None, ge=0, le=_MAX_SEQ),
    session: AsyncSession = Depends(get_db),
) -> CommentaryResponse:
    try:
        return await ai_service.list_commentary(
            session, match_id, limit=limit, after_seq=after_seq
        )
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/{match_id}/summaries",
    response_model=InningsSummaryResponse,
    summary="Persisted grounded innings summaries (newest first)",
)
async def get_summaries(
    match_id: str,
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_db),
) -> InningsSummaryResponse:
    try:
        return await ai_service.list_summaries(session, match_id, limit=limit)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post(
    "/{match_id}/ask",
    response_model=AskResponse,
    summary="Ask a grounded question about the match (auth + rate limit)",
)
async def ask_match(
    match_id: str,
    payload: AskRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
    provider: GroundedProvider = Depends(get_grounded_provider),
) -> AskResponse:
    settings = get_settings()
    # Capture identity before releasing the read transaction: rollback expires
    # ORM instances, and identity must come from the server-side JWT+DB user.
    user_id = user.id
    if len(payload.question) > settings.ask_max_question_length:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Question must be at most "
                f"{settings.ask_max_question_length} characters."
            ),
        )

    try:
        prepared = await ai_service.prepare_ask(session, match_id, payload.question)
    except MatchNotFoundError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    # Controlled facts are now in memory; release the DB connection before the
    # external provider call.
    await session.rollback()

    # Per-user limiter fails closed: abuse protection is not silently bypassed
    # if Redis is unavailable.
    try:
        limit_result = await enforce_rate_limit(
            redis,
            key=f"rl:ask:{user_id}",
            limit=settings.ask_rate_limit_requests,
            window_seconds=settings.ask_rate_limit_window_seconds,
            fail_open=False,
        )
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Ask the Match is temporarily unavailable. Please try again shortly."
            ),
        ) from exc
    if not limit_result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You are asking questions too quickly. Please try again shortly.",
            headers={
                "Retry-After": str(limit_result.retry_after_seconds),
                "X-RateLimit-Limit": str(settings.ask_rate_limit_requests),
                "X-RateLimit-Remaining": "0",
            },
        )

    answer = await ai_service.answer_prepared_ask(prepared, provider)
    return AskResponse(
        match_id=match_id,
        question=payload.question,
        answer=answer.answer,
        intent=answer.intent,
        provider=cast(AiProvider, answer.provider),
        is_fallback=answer.is_fallback,
        refused=answer.refused,
    )
