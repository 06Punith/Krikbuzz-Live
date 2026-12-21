"""Per-process Redis Pub/Sub fan-out for WebSocket subscribers.

Each API process keeps one Redis subscription per match with at least one
local WebSocket client, and fans each event out to bounded per-connection
queues. Bounded queues protect the process from slow clients; the WebSocket
handler closes an overflowing connection so the client can reconnect and replay
from PostgreSQL.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from redis.asyncio import Redis
from redis.asyncio.client import PubSub
from redis.exceptions import RedisError

from app.realtime.channels import MATCH_CHANNEL_PREFIX, match_channel

logger = logging.getLogger(__name__)

# Polling with a timeout below the API client's 5s socket timeout avoids
# redis-py raising TimeoutError on an idle blocking Pub/Sub read.
_READ_TIMEOUT_SECONDS = 1.0
_SUBSCRIBE_CONFIRM_TIMEOUT_SECONDS = 3.0


@dataclass(slots=True, eq=False)
class Subscriber:
    """One WebSocket connection's bounded live-event buffer."""

    queue: asyncio.Queue[dict[str, Any]]
    subscription: _MatchSubscription | None = field(default=None, repr=False)
    # Signalled on failure/overflow so the WebSocket handler wakes immediately
    # without cancelling a pending queue read (which could drop an event).
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    overflowed: bool = False
    failed: bool = False


class _MatchSubscription:
    def __init__(
        self,
        *,
        match_id: str,
        channel: str,
        pubsub: PubSub,
    ) -> None:
        self.match_id = match_id
        self.channel = channel
        self.pubsub = pubsub
        self.subscribers: set[Subscriber] = set()
        self.reader_task: asyncio.Task[None] | None = None


def _decode_event(raw: object) -> dict[str, Any] | None:
    """Validate one Redis payload before it reaches a WebSocket."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(raw, str):
        return None
    try:
        event = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    event_type = event.get("type")
    if not isinstance(event_type, str) or not event_type:
        return None
    if event_type == "ball":
        seq = event.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            return None
    return event


class RealtimeHub:
    """Own the process's live Redis subscriptions and local fan-out queues."""

    def __init__(
        self,
        redis: Redis,
        *,
        buffer_limit: int = 1000,
        channel_prefix: str = MATCH_CHANNEL_PREFIX,
    ) -> None:
        if buffer_limit < 1:
            raise ValueError("buffer_limit must be positive")
        self.redis = redis
        self.buffer_limit = buffer_limit
        self.channel_prefix = channel_prefix
        self._lock = asyncio.Lock()
        self._subscriptions: dict[str, _MatchSubscription] = {}

    @property
    def active_matches(self) -> int:
        return len(self._subscriptions)

    async def subscribe(self, match_id: str) -> Subscriber:
        """Subscribe to a match channel and return this connection's buffer.

        The Redis subscription is confirmed before the caller starts its
        PostgreSQL replay, so deliveries committed during replay are buffered
        rather than lost.
        """
        subscriber = Subscriber(queue=asyncio.Queue(maxsize=self.buffer_limit))
        async with self._lock:
            subscription = self._subscriptions.get(match_id)
            if subscription is None:
                channel = match_channel(match_id, prefix=self.channel_prefix)
                pubsub = self.redis.pubsub()
                try:
                    await pubsub.subscribe(channel)
                    await self._confirm_subscription(pubsub, channel)
                except Exception:
                    await self._safe_close(pubsub)
                    raise
                subscription = _MatchSubscription(
                    match_id=match_id,
                    channel=channel,
                    pubsub=pubsub,
                )
                self._subscriptions[match_id] = subscription
                subscription.reader_task = asyncio.create_task(
                    self._read_loop(subscription),
                    name=f"realtime-{match_id}",
                )
                logger.info("Subscribed to live channel for match %s", match_id)
            subscriber.subscription = subscription
            subscription.subscribers.add(subscriber)
        return subscriber

    async def unsubscribe(self, match_id: str, subscriber: Subscriber) -> None:
        """Remove a connection; close Redis subscription when it was the last."""
        subscription = subscriber.subscription
        if subscription is None:
            return
        async with self._lock:
            subscription.subscribers.discard(subscriber)
            subscriber.subscription = None
            if subscription.subscribers:
                return
            if self._subscriptions.get(match_id) is subscription:
                del self._subscriptions[match_id]
            reader_task = subscription.reader_task
        if reader_task is not None:
            reader_task.cancel()
            await asyncio.gather(reader_task, return_exceptions=True)
        await self._safe_close(subscription.pubsub)
        logger.info("Closed live channel for match %s", match_id)

    async def close(self) -> None:
        """Stop every subscription; used on API shutdown."""
        async with self._lock:
            subscriptions = list(self._subscriptions.values())
            self._subscriptions.clear()
            for subscription in subscriptions:
                for subscriber in subscription.subscribers:
                    subscriber.failed = True
                    subscriber.wakeup.set()
        for subscription in subscriptions:
            if subscription.reader_task is not None:
                subscription.reader_task.cancel()
                await asyncio.gather(
                    subscription.reader_task,
                    return_exceptions=True,
                )
            await self._safe_close(subscription.pubsub)

    async def _read_loop(self, subscription: _MatchSubscription) -> None:
        try:
            while True:
                message = await subscription.pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=_READ_TIMEOUT_SECONDS,
                )
                if message is None:
                    continue
                if message.get("type") != "message":
                    continue
                event = _decode_event(message.get("data"))
                if event is None:
                    logger.warning(
                        "Ignoring malformed live event for match %s",
                        subscription.match_id,
                    )
                    continue
                self._fan_out(subscription, event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Redis Pub/Sub is not durable. Close affected connections so they
            # reconnect and replay from PostgreSQL after their last seq.
            logger.warning(
                "Live subscription for match %s failed: %s",
                subscription.match_id,
                type(exc).__name__,
            )
            # Take the hub lock so subscribe() cannot attach a new connection to
            # this dead subscription between the failure and its removal.
            async with self._lock:
                for subscriber in list(subscription.subscribers):
                    subscriber.failed = True
                    subscriber.wakeup.set()
                if self._subscriptions.get(subscription.match_id) is subscription:
                    del self._subscriptions[subscription.match_id]

    def _fan_out(self, subscription: _MatchSubscription, event: dict[str, Any]) -> None:
        for subscriber in list(subscription.subscribers):
            if subscriber.failed or subscriber.overflowed:
                continue
            try:
                subscriber.queue.put_nowait(event)
            except asyncio.QueueFull:
                subscriber.overflowed = True
                subscriber.wakeup.set()
                logger.warning(
                    "Live buffer overflow for match %s; closing slow connection",
                    subscription.match_id,
                )

    @staticmethod
    async def _confirm_subscription(pubsub: PubSub, channel: str) -> None:
        """Wait for Redis's subscribe confirmation before replay starts."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _SUBSCRIBE_CONFIRM_TIMEOUT_SECONDS
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise RedisError("Redis subscription confirmation timed out")
            message = await pubsub.get_message(
                ignore_subscribe_messages=False,
                timeout=remaining,
            )
            if message is None:
                continue
            if message.get("type") == "subscribe" and message.get("channel") == channel:
                return

    @staticmethod
    async def _safe_close(pubsub: PubSub) -> None:
        try:
            await pubsub.aclose()
        except Exception:
            logger.debug("Redis pubsub did not close cleanly", exc_info=True)
