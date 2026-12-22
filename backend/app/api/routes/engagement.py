"""Prediction, leaderboard and moderated fan chat endpoints."""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.moderation import (
    ModerationProvider,
    ModerationProviderError,
    get_moderation_provider,
)
from app.api.deps import get_current_user, get_optional_current_user
from app.core.config import get_settings
from app.core.rate_limit import RateLimiterUnavailable, enforce_rate_limit
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.schemas.engagement import (
    ChatHistoryResponse,
    ChatMessageItem,
    ChatMessageRequest,
    LeaderboardResponse,
    PredictionItem,
    PredictionRequest,
    PredictionStateResponse,
)
from app.services import chat_service, leaderboard_service, prediction_service
from app.services.prediction_service import (
    PredictionConflictError,
    PredictionMatchNotFoundError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/matches", tags=["engagement"])


@router.get(
    "/{match_id}/predictions",
    response_model=PredictionStateResponse,
    summary="Current fan prediction state for the open over",
)
async def get_predictions(
    match_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PredictionStateResponse:
    try:
        settled = await prediction_service.reconcile_unsettled_predictions(
            session, match_id
        )
        if settled:
            await session.commit()
        return await prediction_service.get_prediction_state(session, match_id, user)
    except PredictionMatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post(
    "/{match_id}/predictions",
    response_model=PredictionItem,
    summary="Predict the run bucket for the next upcoming over (auth required)",
)
async def create_prediction(
    match_id: str,
    payload: PredictionRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> PredictionItem:
    try:
        item = await prediction_service.submit_prediction(
            session, match_id, user, payload
        )
        await session.commit()
        return item
    except PredictionMatchNotFoundError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PredictionConflictError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc


@router.get(
    "/{match_id}/leaderboard",
    response_model=LeaderboardResponse,
    summary="Persisted prediction leaderboard (optional pagination)",
)
async def get_leaderboard(
    match_id: str,
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User | None = Depends(get_optional_current_user),
    session: AsyncSession = Depends(get_db),
) -> LeaderboardResponse:
    try:
        settled = await prediction_service.reconcile_unsettled_predictions(
            session, match_id
        )
        if settled:
            await session.commit()
        return await leaderboard_service.get_leaderboard(
            session,
            match_id,
            current_user_id=current_user.id if current_user is not None else None,
            limit=limit,
            offset=offset,
        )
    except leaderboard_service.LeaderboardMatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.get(
    "/{match_id}/chat",
    response_model=ChatHistoryResponse,
    summary="Accepted chat history in ascending order (paginated)",
)
async def get_chat_history(
    match_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    before: datetime | None = Query(default=None),
    after: datetime | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> ChatHistoryResponse:
    try:
        return await chat_service.get_chat_history(
            session, match_id, limit=limit, before=before, after=after
        )
    except chat_service.ChatMatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc


@router.post(
    "/{match_id}/chat",
    response_model=ChatMessageItem,
    summary="Send a moderated fan chat message (auth + rate limit + AI moderation)",
)
async def post_chat_message(
    match_id: str,
    payload: ChatMessageRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
    moderator: ModerationProvider = Depends(get_moderation_provider),
) -> ChatMessageItem:
    settings = get_settings()
    try:
        await chat_service.require_match(session, match_id)
    except chat_service.ChatMatchNotFoundError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    # Capture identity before releasing the read transaction: rollback expires
    # ORM instances, and identity must come from the server-side JWT+DB user.
    user_id = user.id
    display_name = user.name
    await session.rollback()

    # The limiter runs before moderation: every structurally valid attempt for
    # an existing match consumes a slot, including attempts moderation rejects.
    try:
        limit_result = await enforce_rate_limit(
            redis,
            key=f"rl:chat:{user_id}",
            limit=settings.chat_rate_limit_messages,
            window_seconds=settings.chat_rate_limit_window_seconds,
            fail_open=False,
        )
    except RateLimiterUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chat is temporarily unavailable. Please try again shortly.",
        ) from exc
    if not limit_result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "You are sending messages too quickly. Please wait before trying again."
            ),
            headers={
                "Retry-After": str(limit_result.retry_after_seconds),
                "X-RateLimit-Limit": str(settings.chat_rate_limit_messages),
                "X-RateLimit-Remaining": "0",
            },
        )

    moderation_unavailable = (
        "Chat moderation is temporarily unavailable. Please try again later."
    )
    try:
        decision = await moderator.moderate(payload.text)
    except ModerationProviderError as exc:
        logger.warning(
            "Chat moderation unavailable for match %s (%s)",
            match_id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=moderation_unavailable,
        ) from exc
    except Exception as exc:  # Provider bugs must fail closed, never allow.
        logger.exception("Unexpected chat moderation failure for match %s", match_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=moderation_unavailable,
        ) from exc

    if not decision.allowed:
        logger.info(
            "Chat message rejected by moderation: match=%s user=%s category=%s",
            match_id,
            user_id,
            decision.category,
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Message rejected by moderation ({decision.category}).",
        )

    try:
        item = await chat_service.create_chat_message(
            session,
            match_id=match_id,
            user_id=user_id,
            display_name=display_name,
            text=payload.text,
            moderation_category=decision.category,
            moderation_reason=decision.reason,
        )
        await session.commit()
        return item
    except Exception:
        await session.rollback()
        raise
