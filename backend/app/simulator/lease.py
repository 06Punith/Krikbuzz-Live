"""Redis leader lease with fencing token for the demo simulator.

Only the holder of ``krikbuzz:simulator:leader`` writes deliveries. The lease
carries a monotonically increasing fencing token that is also stored in
PostgreSQL, so a paused former leader cannot commit after a new leader claims
ownership.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable
from typing import Any, cast

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

SIMULATOR_LEASE_KEY = "krikbuzz:simulator:leader"
SIMULATOR_FENCE_KEY = "krikbuzz:simulator:fence"
SIMULATOR_HEARTBEAT_KEY = "krikbuzz:simulator:heartbeat"

# Atomically check the lease is free, allocate the next fencing token and write
# the lease. Allocating only after the free check keeps tokens tied to grants.
_ACQUIRE_SCRIPT = """
if redis.call('exists', KEYS[1]) == 1 then
  return nil
end
local token = redis.call('incr', KEYS[2])
redis.call('set', KEYS[1], token .. ':' .. ARGV[1], 'PX', ARGV[2])
return token
"""

_RENEW_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""

# Redis is not durable storage. If its key is lost while PostgreSQL still has
# the last fencing token, raise the counter above that floor before retrying.
_FENCE_FLOOR_SCRIPT = """
local floor = tonumber(ARGV[1])
local raw = redis.call('get', KEYS[1])
local current = 0
if raw then
  current = tonumber(raw) or 0
end
if current < floor then
  redis.call('set', KEYS[1], tostring(floor))
  return floor
end
return current
"""


class LeaderLease:
    def __init__(
        self,
        redis: Redis,
        *,
        key: str = SIMULATOR_LEASE_KEY,
        fence_key: str = SIMULATOR_FENCE_KEY,
        ttl_ms: int = 10_000,
        owner_id: str | None = None,
    ) -> None:
        if ttl_ms < 1:
            raise ValueError("ttl_ms must be positive")
        self.redis = redis
        self.key = key
        self.fence_key = fence_key
        self.ttl_ms = ttl_ms
        self.owner_id = owner_id or uuid.uuid4().hex
        self.token: int | None = None
        self._value: str | None = None

    @property
    def is_leader(self) -> bool:
        return self.token is not None

    async def try_acquire(self) -> int | None:
        """Acquire the lease if free, otherwise confirm we still own it."""
        if self.token is not None:
            return self.token if await self.renew() else None
        try:
            raw = await cast(
                Awaitable[Any],
                self.redis.eval(
                    _ACQUIRE_SCRIPT,
                    2,
                    self.key,
                    self.fence_key,
                    self.owner_id,
                    str(self.ttl_ms),
                ),
            )
        except RedisError:
            logger.warning("Redis unavailable while acquiring simulator lease")
            return None
        if raw is None:
            return None
        token = int(raw)
        self.token = token
        self._value = f"{token}:{self.owner_id}"
        return token

    async def renew(self) -> bool:
        """Extend the lease only if we still hold it."""
        if self.token is None or self._value is None:
            return False
        try:
            result: Any = await cast(
                Awaitable[Any],
                self.redis.eval(
                    _RENEW_SCRIPT, 1, self.key, self._value, str(self.ttl_ms)
                ),
            )
        except RedisError:
            logger.warning("Redis unavailable while renewing simulator lease")
            self._clear()
            return False
        if int(result) != 1:
            self._clear()
            return False
        return True

    async def ensure_fence_at_least(self, floor: int) -> int | None:
        """Never lower the Redis fence counter below PostgreSQL's token."""
        if floor < 0:
            raise ValueError("floor must be non-negative")
        try:
            result: Any = await cast(
                Awaitable[Any],
                self.redis.eval(_FENCE_FLOOR_SCRIPT, 1, self.fence_key, str(floor)),
            )
        except RedisError:
            logger.warning("Redis unavailable while synchronizing fence counter")
            return None
        return int(result)

    async def release(self) -> None:
        if self._value is None:
            self._clear()
            return
        try:
            await cast(
                Awaitable[Any],
                self.redis.eval(_RELEASE_SCRIPT, 1, self.key, self._value),
            )
        except RedisError:
            logger.warning("Redis unavailable while releasing simulator lease")
        finally:
            self._clear()

    def _clear(self) -> None:
        self.token = None
        self._value = None
