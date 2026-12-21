"""Transactional outbox publisher: PostgreSQL -> Redis Pub/Sub.

Each unpublished event is published to its match's Redis channel in insertion
order and marked ``published_at`` only after the Redis publish succeeds. Rows
for a match are locked in the same transaction as their publication, so a
second publisher (or a restarted worker) can never publish the same match out
of order. Publishing is at-least-once: a crash after Redis publish but before
commit republishes the batch, and consumers tolerate duplicates.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models.scoring import OutboxEvent
from app.realtime.channels import OUTBOX_HEARTBEAT_KEY, match_channel

logger = logging.getLogger(__name__)

_CANDIDATE_MATCHES = 16
_OUTBOX_HEARTBEAT_TTL_MS = 10_000


class OutboxPublisher:
    """Drain unpublished outbox rows to Redis in per-match insertion order."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        redis: Redis,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory
        self.redis = redis
        self.batch_size = int(self.settings.outbox_batch_size)
        self.poll_interval = float(self.settings.outbox_poll_interval_seconds)
        self.retry_delay = float(self.settings.outbox_retry_seconds)
        self.channel_prefix = self.settings.realtime_channel_prefix
        self._stop = asyncio.Event()
        self.published = 0

    def request_stop(self) -> None:
        self._stop.set()

    async def _wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            return

    async def publish_one_batch(self) -> int:
        """Publish one ordered batch for one match and mark it published.

        Returns the number of events published (0 when nothing is pending).
        On any Redis error the transaction rolls back and no row in the batch
        is marked published, so the next attempt republishes from that batch.
        """
        async with self.session_factory() as session:
            async with session.begin():
                candidates = list(
                    await session.scalars(
                        select(OutboxEvent.match_id)
                        .where(OutboxEvent.published_at.is_(None))
                        .group_by(OutboxEvent.match_id)
                        .order_by(func.min(OutboxEvent.id))
                        .limit(_CANDIDATE_MATCHES)
                    )
                )
                for match_id in candidates:
                    # A per-match advisory lock serializes publishers per match
                    # without blocking unrelated matches. It is released when
                    # this transaction commits or rolls back.
                    locked = await session.scalar(
                        text(
                            "SELECT pg_try_advisory_xact_lock("
                            "hashtextextended(:lock_key, 0))"
                        ),
                        {"lock_key": f"outbox:{match_id}"},
                    )
                    if not locked:
                        continue
                    events = list(
                        await session.scalars(
                            select(OutboxEvent)
                            .where(
                                OutboxEvent.match_id == match_id,
                                OutboxEvent.published_at.is_(None),
                            )
                            .order_by(OutboxEvent.id)
                            .limit(self.batch_size)
                            .with_for_update()
                        )
                    )
                    if not events:
                        continue
                    channel = match_channel(match_id, prefix=self.channel_prefix)
                    published_at = datetime.now(UTC)
                    for event in events:
                        body = json.dumps(
                            event.payload,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        )
                        await self.redis.publish(channel, body)
                        event.published_at = published_at
                    await session.flush()
                    return len(events)
        return 0

    async def _touch_heartbeat(self) -> None:
        await self.redis.set(
            OUTBOX_HEARTBEAT_KEY,
            str(self.published),
            px=_OUTBOX_HEARTBEAT_TTL_MS,
        )

    async def run(self) -> int:
        """Publish continuously until :meth:`request_stop` is called."""
        while not self._stop.is_set():
            try:
                published = await self.publish_one_batch()
                await self._touch_heartbeat()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Outbox publish failed; retrying in %.1fs", self.retry_delay
                )
                await self._wait(self.retry_delay)
                continue
            if published:
                self.published += published
                logger.info(
                    "Outbox published %s event(s) to Redis (total=%s)",
                    published,
                    self.published,
                )
                await asyncio.sleep(0)
                continue
            await self._wait(self.poll_interval)
        return self.published
