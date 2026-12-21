"""Real PostgreSQL/Redis tests for the transactional outbox publisher."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.models.match import Match, MatchCycle
from app.models.scoring import OutboxEvent
from app.realtime.channels import OUTBOX_HEARTBEAT_KEY, match_channel
from app.realtime.outbox_publisher import OutboxPublisher
from app.services.cricket_engine import DeliverySpec
from app.simulator.demo_data import DEMO_MATCH_ID
from tests.cricket_helpers import deliver_sequence, initialize_demo


def _channel(match_id: str) -> str:
    return match_channel(match_id, prefix=get_settings().realtime_channel_prefix)


def _publisher_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "outbox_batch_size": 200,
        "outbox_poll_interval_seconds": 0.01,
        "outbox_retry_seconds": 0.01,
    }
    values.update(overrides)
    return get_settings().model_copy(update=values)


def _make_publisher(
    *,
    redis: Any | None = None,
    **settings_overrides: Any,
) -> OutboxPublisher:
    return OutboxPublisher(
        session_factory=get_session_factory(),
        redis=redis if redis is not None else get_redis(),
        settings=_publisher_settings(**settings_overrides),
    )


def _ball_event(match_id: str, seq: int) -> dict[str, Any]:
    return {
        "type": "ball",
        "match_id": match_id,
        "seq": seq,
        "ball_id": f"synthetic-{match_id}-{seq}",
    }


async def _subscribe(channel: str) -> Any:
    pubsub = get_redis().pubsub()
    await pubsub.subscribe(channel)
    for _ in range(50):
        message = await pubsub.get_message(ignore_subscribe_messages=False, timeout=0.2)
        if (
            message is not None
            and message.get("type") == "subscribe"
            and message.get("channel") == channel
        ):
            return pubsub
    await pubsub.aclose()
    raise AssertionError(f"Redis did not confirm subscription to {channel}")


async def _collect(
    pubsub: Any, count: int, *, wait_seconds: float = 3.0
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_seconds
    while len(messages) < count:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break
        message = await pubsub.get_message(
            ignore_subscribe_messages=True,
            timeout=min(0.1, remaining),
        )
        if message is None or message.get("type") != "message":
            continue
        messages.append(
            {
                "channel": message["channel"],
                "payload": json.loads(message["data"]),
            }
        )
    return messages


async def _load_outbox() -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        rows = list(await session.scalars(select(OutboxEvent).order_by(OutboxEvent.id)))
        session.expunge_all()
        return rows


async def _create_match_events(
    match_id: str,
    events: list[tuple[str, dict[str, Any], int | None]],
) -> list[int]:
    """Create a match/cycle plus explicit outbox rows for transport tests."""
    ids: list[int] = []
    async with get_session_factory()() as session:
        async with session.begin():
            session.add(
                Match(
                    id=match_id,
                    name=f"Synthetic {match_id}",
                    format="T20",
                    status="live",
                    is_simulated=True,
                    fencing_token=0,
                )
            )
            await session.flush()
            cycle = MatchCycle(match_id=match_id, cycle_number=1, status="live")
            session.add(cycle)
            await session.flush()
            for event_type, payload, seq in events:
                row = OutboxEvent(
                    match_id=match_id,
                    cycle_id=cycle.id,
                    seq=seq,
                    event_type=event_type,
                    payload=payload,
                )
                session.add(row)
                await session.flush()
                ids.append(row.id)
    return ids


async def test_publisher_publishes_atomically_inserted_rows_in_order() -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec() for _ in range(3)])

    rows = await _load_outbox()
    assert [row.event_type for row in rows] == [
        "match_started",
        "cycle_started",
        "innings_started",
        "ball",
        "ball",
        "ball",
    ]
    assert len({row.payload["type"] for row in rows}) == 4

    channel = _channel(DEMO_MATCH_ID)
    pubsub = await _subscribe(channel)
    try:
        publisher = _make_publisher()
        assert await publisher.publish_one_batch() == 6
        messages = await _collect(pubsub, 6)
    finally:
        await pubsub.aclose()

    assert [message["channel"] for message in messages] == [channel] * 6
    assert [message["payload"] for message in messages] == [row.payload for row in rows]
    ball_messages = [
        message["payload"]
        for message in messages
        if message["payload"]["type"] == "ball"
    ]
    assert [payload["seq"] for payload in ball_messages] == [1, 2, 3]
    for payload in ball_messages:
        assert payload["match_id"] == DEMO_MATCH_ID
        assert "score" in payload and "ball_id" in payload

    updated = await _load_outbox()
    assert all(row.published_at is not None for row in updated)
    assert len({row.published_at for row in updated}) == 1

    # A second poll is a no-op: published rows are never republished.
    publisher = _make_publisher()
    assert await publisher.publish_one_batch() == 0


async def test_batches_preserve_per_match_order_across_polls() -> None:
    match_id = "batch-match"
    await _create_match_events(
        match_id,
        [("ball", _ball_event(match_id, seq), seq) for seq in range(1, 6)],
    )

    pubsub = await _subscribe(_channel(match_id))
    try:
        publisher = _make_publisher(outbox_batch_size=2)
        counts = [await publisher.publish_one_batch() for _ in range(4)]
        messages = await _collect(pubsub, 5)
    finally:
        await pubsub.aclose()

    assert counts == [2, 2, 1, 0]
    assert [message["payload"]["seq"] for message in messages] == [1, 2, 3, 4, 5]
    rows = await _load_outbox()
    assert all(row.published_at is not None for row in rows)


async def test_publisher_keeps_matches_on_separate_channels_in_order() -> None:
    for match_id, last_seq in (("match-a", 3), ("match-b", 2)):
        await _create_match_events(
            match_id,
            [
                ("ball", _ball_event(match_id, seq), seq)
                for seq in range(1, last_seq + 1)
            ],
        )

    pubsub_a = await _subscribe(_channel("match-a"))
    pubsub_b = await _subscribe(_channel("match-b"))
    try:
        publisher = _make_publisher()
        published = 0
        while True:
            count = await publisher.publish_one_batch()
            if count == 0:
                break
            published += count
        messages_a = await _collect(pubsub_a, 3)
        messages_b = await _collect(pubsub_b, 2)
    finally:
        await pubsub_a.aclose()
        await pubsub_b.aclose()

    assert published == 5
    assert [message["payload"]["seq"] for message in messages_a] == [1, 2, 3]
    assert [message["payload"]["seq"] for message in messages_b] == [1, 2]
    assert {message["payload"]["match_id"] for message in messages_a} == {"match-a"}
    assert {message["payload"]["match_id"] for message in messages_b} == {"match-b"}
    rows = await _load_outbox()
    assert len(rows) == 5
    assert all(row.published_at is not None for row in rows)


class _FlakyRedis:
    """Publish the first event for real, then fail like a mid-batch outage."""

    def __init__(self, real: Redis, *, fail_at_call: int) -> None:
        self.real = real
        self.fail_at_call = fail_at_call
        self.calls = 0

    async def publish(self, channel: str, message: str) -> int:
        self.calls += 1
        if self.calls >= self.fail_at_call:
            raise RedisError("simulated publish outage")
        return int(await self.real.publish(channel, message))


async def test_publish_failure_rolls_back_marks_and_retries_at_least_once() -> None:
    match_id = "retry-match"
    await _create_match_events(
        match_id,
        [("ball", _ball_event(match_id, seq), seq) for seq in range(1, 4)],
    )

    channel = _channel(match_id)
    pubsub = await _subscribe(channel)
    try:
        flaky = _FlakyRedis(get_redis(), fail_at_call=2)
        failing_publisher = _make_publisher(redis=flaky)
        with pytest.raises(RedisError):
            await failing_publisher.publish_one_batch()

        first_attempt = await _collect(pubsub, 1)
        assert [message["payload"]["seq"] for message in first_attempt] == [1]
        rolled_back = await _load_outbox()
        assert [row.published_at for row in rolled_back] == [None, None, None]

        retry_publisher = _make_publisher()
        assert await retry_publisher.publish_one_batch() == 3
        retried = await _collect(pubsub, 3)
    finally:
        await pubsub.aclose()

    # The first event was delivered before the failure, then the whole batch was
    # republished: duplicates are allowed, but order never goes backwards.
    assert [message["payload"]["seq"] for message in retried] == [1, 2, 3]
    assert [message["payload"]["seq"] for message in first_attempt + retried] == [
        1,
        1,
        2,
        3,
    ]
    updated = await _load_outbox()
    assert all(row.published_at is not None for row in updated)


class _SlowRedis:
    def __init__(self, real: Redis, *, delay: float = 0.002) -> None:
        self.real = real
        self.delay = delay

    async def publish(self, channel: str, message: str) -> int:
        await asyncio.sleep(self.delay)
        return int(await self.real.publish(channel, message))


async def test_concurrent_publishers_never_reorder_or_duplicate_a_match() -> None:
    match_id = "race-match"
    total = 40
    await _create_match_events(
        match_id,
        [("ball", _ball_event(match_id, seq), seq) for seq in range(1, total + 1)],
    )

    pubsub = await _subscribe(_channel(match_id))
    publishers = [
        _make_publisher(
            redis=_SlowRedis(get_redis()),
            outbox_batch_size=3,
        )
        for _ in range(2)
    ]

    async def drain(publisher: OutboxPublisher) -> int:
        published = 0
        for _ in range(500):
            count = await publisher.publish_one_batch()
            published += count
            if count == 0:
                rows = await _load_outbox()
                if all(row.published_at is not None for row in rows):
                    return published
                await asyncio.sleep(0.001)
        raise AssertionError("Publisher did not finish draining synthetic rows")

    try:
        totals = await asyncio.wait_for(
            asyncio.gather(*(drain(publisher) for publisher in publishers)),
            timeout=20.0,
        )
        messages = await _collect(pubsub, total)
    finally:
        await pubsub.aclose()

    assert sum(totals) == total
    assert [message["payload"]["seq"] for message in messages] == list(
        range(1, total + 1)
    )
    rows = await _load_outbox()
    assert len(rows) == total
    assert all(row.published_at is not None for row in rows)


async def test_run_loop_writes_heartbeat_and_stops_cleanly() -> None:
    match_id = "heartbeat-match"
    await _create_match_events(
        match_id,
        [("ball", _ball_event(match_id, 1), 1)],
    )
    publisher = _make_publisher(
        outbox_poll_interval_seconds=0.01,
        outbox_retry_seconds=0.01,
    )
    task = asyncio.create_task(publisher.run())
    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 3.0
        heartbeat: str | None = None
        while loop.time() < deadline:
            rows = await _load_outbox()
            heartbeat = await get_redis().get(OUTBOX_HEARTBEAT_KEY)
            if rows[0].published_at is not None and heartbeat == "1":
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("Outbox worker did not publish and heartbeat")
    finally:
        publisher.request_stop()
        published = await asyncio.wait_for(task, timeout=2.0)

    assert published == 1
    assert heartbeat == "1"
    ttl_ms = await get_redis().pttl(OUTBOX_HEARTBEAT_KEY)
    assert ttl_ms > 0
