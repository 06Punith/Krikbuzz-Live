"""Autonomous demo simulator loop with Redis lease and fencing."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.services.cricket_engine import DeliverySpec
from app.services.scoring_service import (
    DeliveryContext,
    MatchNotFoundError,
    StaleSimulatorLeaseError,
    claim_fencing_token,
    ensure_demo_match,
    generate_delivery,
    get_fencing_token,
)
from app.simulator.demo_data import DEMO_MATCH_ID
from app.simulator.lease import (
    SIMULATOR_FENCE_KEY,
    SIMULATOR_HEARTBEAT_KEY,
    SIMULATOR_LEASE_KEY,
    LeaderLease,
)
from app.simulator.outcomes import DemoOutcomeGenerator

logger = logging.getLogger(__name__)

SleepFn = Callable[[float], Awaitable[object]]
ChooserFn = Callable[[DeliveryContext], DeliverySpec]


class DemoSimulator:
    """Continuously scores one delivery per interval while holding the lease."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis,
        settings: Settings | None = None,
        chooser: ChooserFn | None = None,
        rng: random.Random | None = None,
        sleep: SleepFn | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory
        self.redis = redis
        self.interval = float(self.settings.simulator_interval_seconds)
        self.retry_delay = float(self.settings.simulator_retry_seconds)
        self.lease_ttl_ms = int(self.settings.simulator_lease_ttl_seconds * 1000)
        self.chooser = chooser or DemoOutcomeGenerator(rng or random.Random()).choose
        self.lease = LeaderLease(
            redis,
            key=SIMULATOR_LEASE_KEY,
            fence_key=SIMULATOR_FENCE_KEY,
            ttl_ms=self.lease_ttl_ms,
        )
        self._stop = asyncio.Event()
        self._sleep_override = sleep
        self._heartbeat_ttl_ms = max(int(self.interval * 4000), 10_000)
        self.deliveries = 0

    def request_stop(self) -> None:
        self._stop.set()

    async def _wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        if self._sleep_override is not None:
            await self._sleep_override(seconds)
            return
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            return

    async def _ensure_demo(self) -> bool:
        while not self._stop.is_set():
            try:
                async with self.session_factory() as session:
                    async with session.begin():
                        await ensure_demo_match(session)
                return True
            except Exception:
                logger.exception(
                    "Demo match initialization failed; retrying in %.1fs",
                    self.retry_delay,
                )
                await self._wait(self.retry_delay)
        return False

    async def _claim_fencing_token(self, token: int) -> bool:
        try:
            async with self.session_factory() as session:
                async with session.begin():
                    await claim_fencing_token(session, DEMO_MATCH_ID, token)
            return True
        except StaleSimulatorLeaseError:
            logger.warning(
                "Simulator fencing token %s is stale; re-synchronizing", token
            )
            await self.lease.release()
            await self._sync_fence_floor()
            return False
        except Exception:
            logger.exception("Could not claim simulator fencing token %s", token)
        await self.lease.release()
        return False

    async def _sync_fence_floor(self) -> None:
        """Raise Redis's fence counter to PostgreSQL's token after Redis loss."""
        try:
            async with self.session_factory() as session:
                current = await get_fencing_token(session, DEMO_MATCH_ID)
        except Exception:
            logger.exception("Could not read current fencing token from database")
            return
        await self.lease.ensure_fence_at_least(current)

    async def _heartbeat(self, token: int) -> None:
        try:
            await self.redis.set(
                SIMULATOR_HEARTBEAT_KEY,
                f"{token}:{self.deliveries}",
                px=self._heartbeat_ttl_ms,
            )
        except RedisError:
            logger.warning("Could not refresh simulator heartbeat in Redis")

    async def run(self, *, max_deliveries: int | None = None) -> int:
        if not await self._ensure_demo():
            return 0
        token: int | None = None
        try:
            while not self._stop.is_set():
                if max_deliveries is not None and self.deliveries >= max_deliveries:
                    break
                if token is None:
                    token = await self.lease.try_acquire()
                    if token is None:
                        await self._wait(self.retry_delay)
                        continue
                    if not await self._claim_fencing_token(token):
                        token = None
                        await self._wait(self.retry_delay)
                        continue
                    logger.info(
                        "Simulator acquired demo leadership "
                        "(fencing_token=%s, interval=%.2fs)",
                        token,
                        self.interval,
                    )
                elif not await self.lease.renew():
                    logger.warning("Simulator lost demo leadership; pausing writes")
                    token = None
                    await self._wait(self.retry_delay)
                    continue

                try:
                    async with self.session_factory() as session:
                        async with session.begin():
                            recorded = await generate_delivery(
                                session,
                                DEMO_MATCH_ID,
                                self.chooser,
                                fencing_token=token,
                            )
                except StaleSimulatorLeaseError:
                    logger.warning("Simulator rejected stale fencing token %s", token)
                    await self.lease.release()
                    token = None
                    await self._wait(self.retry_delay)
                    continue
                except MatchNotFoundError:
                    logger.warning(
                        "Demo match missing during simulation; reinitializing"
                    )
                    if not await self._ensure_demo():
                        break
                    continue
                except Exception:
                    logger.exception(
                        "Simulator delivery failed; keeping leadership and retrying"
                    )
                    await self._wait(self.retry_delay)
                    continue

                self.deliveries += 1
                await self._heartbeat(token)
                if recorded.innings_completed:
                    logger.info(
                        "seq=%s cycle=%s innings=%s completed at %s/%s (%s ov)",
                        recorded.seq,
                        recorded.cycle_number,
                        recorded.innings_number,
                        recorded.total_runs,
                        recorded.wickets,
                        recorded.overs,
                    )
                else:
                    logger.info(
                        "seq=%s cycle=%s innings=%s over=%s.%s score=%s/%s (%s ov)",
                        recorded.seq,
                        recorded.cycle_number,
                        recorded.innings_number,
                        recorded.over_number,
                        recorded.delivery_in_over,
                        recorded.total_runs,
                        recorded.wickets,
                        recorded.overs,
                    )
                if recorded.cycle_completed:
                    logger.info(
                        "cycle=%s completed; started cycle=%s",
                        recorded.cycle_number,
                        recorded.new_cycle_number,
                    )
                if max_deliveries is not None and self.deliveries >= max_deliveries:
                    break
                await self._wait(self.interval)
        finally:
            await self.lease.release()
        return self.deliveries
