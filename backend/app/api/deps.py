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


async def get_current_user(
    payload: TokenPayload = Depends(get_token_payload),
    session: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> User:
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


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges are required.",
        )
    return user
