from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_token_payload
from app.core.rate_limit import AuthRateLimiter
from app.core.security import TokenPayload
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import AuthResponse, LoginRequest, SignupRequest, UserPublic
from app.services.auth_service import (
    EmailAlreadyRegistered,
    RevocationUnavailable,
    authenticate_user,
    is_token_revoked,
    issue_access_token,
    revoke_token,
    signup_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/signup",
    response_model=AuthResponse,
    dependencies=[Depends(AuthRateLimiter("signup"))],
    summary="Create a fan account",
)
async def signup(
    payload: SignupRequest, session: AsyncSession = Depends(get_db)
) -> AuthResponse:
    try:
        user, token, expires_in = await signup_user(session, payload)
    except EmailAlreadyRegistered:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from None
    return AuthResponse(
        token=token,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(AuthRateLimiter("login"))],
    summary="Exchange credentials for an access token",
)
async def login(
    payload: LoginRequest, session: AsyncSession = Depends(get_db)
) -> AuthResponse:
    user = await authenticate_user(
        session, email=str(payload.email), password=payload.password
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = issue_access_token(user)
    return AuthResponse(
        token=token,
        expires_in=expires_in,
        user=UserPublic.model_validate(user),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke the presented access token",
)
async def logout(
    payload: TokenPayload = Depends(get_token_payload),
    redis: Redis = Depends(get_redis),
) -> Response:
    try:
        if await is_token_revoked(redis, jti=payload.jti):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has already been revoked.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        await revoke_token(redis, jti=payload.jti, expires_at=payload.expires_at)
    except RevocationUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Logout is temporarily unavailable. Please try again.",
        ) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserPublic, summary="Current authenticated account")
async def me(user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(user)
