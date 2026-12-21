import logging
import math
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, cast

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.db.redis import get_redis
from app.utils.http import client_ip

logger = logging.getLogger(__name__)

# Atomic sliding-window limiter. Redis server time is used so multiple API
# instances share one clock; unique members prevent collapsing requests.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local member = ARGV[1]
local limit = tonumber(ARGV[2])
local window_ms = tonumber(ARGV[3])

local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window_ms)
local count = redis.call('ZCARD', key)

if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry_ms = window_ms
  if oldest[2] then
    retry_ms = math.max(1, tonumber(oldest[2]) + window_ms - now)
  end
  return {0, count, retry_ms}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window_ms)
return {1, count + 1, 0}
"""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    retry_after_seconds: int


class RateLimiterUnavailable(Exception):
    """Raised when a fail-closed limiter cannot reach Redis."""


async def enforce_rate_limit(
    redis: Redis,
    *,
    key: str,
    limit: int,
    window_seconds: int,
    fail_open: bool = True,
) -> RateLimitResult:
    """Apply a rolling-window limit and return the decision.

    ``fail_open=True`` keeps auth endpoints available during a Redis outage.
    ``fail_open=False`` (used by chat in Phase 4) refuses requests instead of
    silently bypassing abuse protection.
    """
    member = f"{uuid.uuid4().hex}"
    try:
        # redis-py types eval() loosely; the Lua script returns a 3-element array.
        raw = await cast(
            Awaitable[Any],
            redis.eval(
                _SLIDING_WINDOW_LUA,
                1,
                key,
                member,
                str(int(limit)),
                str(int(window_seconds * 1000)),
            ),
        )
        allowed, count, retry_ms = int(raw[0]), int(raw[1]), int(raw[2])
    except RedisError as exc:
        logger.error("Rate limiter unavailable: %s", type(exc).__name__)
        if fail_open:
            return RateLimitResult(allowed=True, remaining=limit, retry_after_seconds=0)
        raise RateLimiterUnavailable from exc

    if allowed:
        return RateLimitResult(
            allowed=True,
            remaining=max(0, limit - count),
            retry_after_seconds=0,
        )
    return RateLimitResult(
        allowed=False,
        remaining=0,
        retry_after_seconds=max(1, math.ceil(retry_ms / 1000)),
    )


class AuthRateLimiter:
    """Per-client-IP limiter dependency for authentication endpoints."""

    def __init__(self, scope: str) -> None:
        self.scope = scope

    async def __call__(self, request: Request) -> None:
        settings = get_settings()
        redis = get_redis()
        identity = client_ip(request, trust_proxy=settings.trust_proxy_headers)
        result = await enforce_rate_limit(
            redis,
            key=f"rl:auth:{self.scope}:{identity}",
            limit=settings.auth_rate_limit_attempts,
            window_seconds=settings.auth_rate_limit_window_seconds,
            fail_open=True,
        )
        if not result.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many attempts. Please wait before trying again.",
                headers={
                    "Retry-After": str(result.retry_after_seconds),
                    "X-RateLimit-Limit": str(settings.auth_rate_limit_attempts),
                    "X-RateLimit-Remaining": "0",
                },
            )
