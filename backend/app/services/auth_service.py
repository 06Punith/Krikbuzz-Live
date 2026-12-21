from __future__ import annotations

import logging
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.auth import SignupRequest

logger = logging.getLogger(__name__)

# Evaluating a hash for unknown emails keeps timing similar to a wrong password.
_DUMMY_HASH = hash_password("krikbuzz-dummy-password-4c1d9e7a")


class EmailAlreadyRegistered(Exception):
    pass


class RevocationUnavailable(Exception):
    """Redis could not record or verify a token revocation."""


def _revoked_key(jti: str) -> str:
    return f"auth:revoked:{jti}"


def issue_access_token(user: User) -> tuple[str, int]:
    token, expires_at = create_access_token(user_id=user.id, role=user.role)
    expires_in = max(1, int((expires_at - datetime.now(UTC)).total_seconds()))
    return token, expires_in


async def signup_user(
    session: AsyncSession, data: SignupRequest
) -> tuple[User, str, int]:
    user = User(
        email=str(data.email).lower(),
        name=data.name,
        password_hash=hash_password(data.password),
        role="fan",
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise EmailAlreadyRegistered from None
    await session.refresh(user)
    token, expires_in = issue_access_token(user)
    return user, token, expires_in


async def authenticate_user(
    session: AsyncSession, *, email: str, password: str
) -> User | None:
    result = await session.execute(select(User).where(User.email == email.lower()))
    user = result.scalar_one_or_none()
    stored_hash = user.password_hash if user is not None else _DUMMY_HASH
    password_valid = verify_password(password, stored_hash)
    if user is None or not password_valid or not user.is_active:
        return None
    return user


async def revoke_token(redis: Redis, *, jti: str, expires_at: datetime) -> None:
    ttl = int((expires_at - datetime.now(UTC)).total_seconds())
    ttl = max(1, ttl)
    try:
        await redis.set(_revoked_key(jti), "1", ex=ttl)
    except RedisError as exc:
        logger.error("Could not persist token revocation: %s", type(exc).__name__)
        raise RevocationUnavailable from exc


async def is_token_revoked(redis: Redis, *, jti: str) -> bool:
    """Fail closed: if Redis cannot confirm revocation status, reject the request.

    A short outage of Redis affecting authenticated requests is preferable to
    honouring tokens that users believe they logged out.
    """
    try:
        return bool(await redis.exists(_revoked_key(jti)))
    except RedisError as exc:
        logger.error("Revocation check unavailable: %s", type(exc).__name__)
        raise RevocationUnavailable from exc
