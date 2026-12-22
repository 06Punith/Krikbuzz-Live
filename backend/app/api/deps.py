from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import TokenError, TokenPayload, decode_access_token
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.services.auth_service import (
    RevocationUnavailable,
    is_token_revoked,
)

bearer_scheme = HTTPBearer(auto_error=False)

_WWW_AUTH = {"WWW-Authenticate": "Bearer"}


def _unauthorized(detail: str = "Authentication required.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers=_WWW_AUTH,
    )


async def get_token_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> TokenPayload:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Missing bearer token.")
    try:
        return decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized("Invalid or expired token.") from exc


async def _load_authenticated_user(
    credentials: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
    redis: Redis,
) -> User | None:
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer":
        raise _unauthorized("Missing bearer token.")
    try:
        payload = decode_access_token(credentials.credentials)
    except TokenError as exc:
        raise _unauthorized("Invalid or expired token.") from exc
    try:
        revoked = await is_token_revoked(redis, jti=payload.jti)
    except RevocationUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service is temporarily unavailable.",
        ) from exc
    if revoked:
        raise _unauthorized("Token has been revoked.")

    # Reload the account so role changes, promotion and deactivation take effect
    # immediately. The role claim inside the JWT is informational only.
    user = await session.get(User, payload.user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Account is unavailable.")
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> User:
    user = await _load_authenticated_user(credentials, session, redis)
    if user is None:
        raise _unauthorized("Missing bearer token.")
    return user


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    session: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> User | None:
    """Return the authenticated user when a valid token is present, else None.

    A token that is provided but invalid/revoked still fails with 401 rather
    than being silently downgraded to anonymous.
    """
    return await _load_authenticated_user(credentials, session, redis)


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges are required.",
        )
    return user
