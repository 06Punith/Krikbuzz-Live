"""Real PSQL/Redis/WebSocket integration tests for Phase 3 realtime delivery."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import urllib.parse
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.main import app
from app.models.match import Team
from app.models.scoring import Ball, Innings, OutboxEvent
from app.realtime import websocket as websocket_routes
from app.realtime.channels import match_channel
from app.realtime.hub import RealtimeHub
from app.realtime.outbox_publisher import OutboxPublisher
from app.realtime.websocket import (
    CLOSE_INTERNAL_ERROR,
    CLOSE_MATCH_NOT_FOUND,
    CLOSE_POLICY_VIOLATION,
    CLOSE_TRY_AGAIN_LATER,
    CLOSE_UNAUTHENTICATED,
    AuthUnavailableError,
)
from app.services.auth_service import issue_access_token, revoke_token
from app.services.cricket_engine import DeliverySpec
from app.simulator.demo_data import DEMO_MATCH_ID
from tests.ai_helpers import (
    ScriptedGroundedProvider,
    make_worker,
    process_all_jobs,
)
from tests.cricket_helpers import deliver, deliver_sequence, initialize_demo
from tests.cricket_reference import replay_innings_reference
from tests.engagement_helpers import (
    ScriptedModerationProvider,
    make_fan,
    moderation_provider,
)
from tests.helpers import create_user_direct


@pytest.fixture
async def ws_base_url(clean_state: None) -> AsyncIterator[str]:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=0,
        log_level="warning",
        log_config=None,
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
    serve_task = asyncio.create_task(server.serve())
    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        while not server.started:
            if serve_task.done():
                serve_task.result()
            if loop.time() > deadline:
                raise AssertionError("uvicorn server did not start")
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"ws://127.0.0.1:{port}/ws"
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(serve_task, timeout=5.0)
        except TimeoutError:
            serve_task.cancel()
            await asyncio.gather(serve_task, return_exceptions=True)


def _channel(match_id: str) -> str:
    return match_channel(match_id, prefix=get_settings().realtime_channel_prefix)


def _new_hub(redis: Redis, *, buffer_limit: int = 1000) -> RealtimeHub:
    return RealtimeHub(
        redis,
        buffer_limit=buffer_limit,
        channel_prefix=get_settings().realtime_channel_prefix,
    )


def _make_publisher() -> OutboxPublisher:
    return OutboxPublisher(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=get_settings().model_copy(update={"outbox_batch_size": 500}),
    )


async def _drain_outbox() -> int:
    publisher = _make_publisher()
    total = 0
    while True:
        count = await publisher.publish_one_batch()
        if count == 0:
            return total
        total += count


async def _outbox_ball_payloads(
    match_id: str = DEMO_MATCH_ID,
) -> dict[int, dict[str, Any]]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.match_id == match_id,
                    OutboxEvent.event_type == "ball",
                )
                .order_by(OutboxEvent.seq)
            )
        )
        return {int(row.seq): dict(row.payload) for row in rows}


async def _outbox_payloads(match_id: str = DEMO_MATCH_ID) -> list[dict[str, Any]]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.match_id == match_id)
                .order_by(OutboxEvent.id)
            )
        )
        return [dict(row.payload) for row in rows]


def _url(base_url: str, **params: object) -> str:
    query = urllib.parse.urlencode(
        {key: value for key, value in params.items() if value is not None}
    )
    return f"{base_url}?{query}" if query else base_url


async def _wait_until(
    predicate: Callable[[], bool | Awaitable[bool]], *, wait_seconds: float = 3.0
) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_seconds
    while loop.time() < deadline:
        result = predicate()
        if inspect.isawaitable(result):
            result = await result
        if result:
            return True
        await asyncio.sleep(0.005)
    return False


async def _numsub(channel: str) -> int:
    result = await get_redis().pubsub_numsub(channel)
    if not result:
        return 0
    return int(result[0][1])


async def _numsub_is(channel: str, expected: int) -> bool:
    return await _numsub(channel) == expected


async def _recv_json(ws: Any, wait_seconds: float = 2.0) -> dict[str, Any]:
    raw = await asyncio.wait_for(ws.recv(), timeout=wait_seconds)
    assert isinstance(raw, str)
    payload = json.loads(raw)
    assert isinstance(payload, dict)
    return payload


async def _expect_close(
    url: str,
    code: int,
    *,
    headers: dict[str, str] | None = None,
    wait_seconds: float = 2.0,
) -> None:
    async with connect(url, proxy=None, additional_headers=headers) as ws:
        with pytest.raises(ConnectionClosed) as excinfo:
            await asyncio.wait_for(ws.recv(), timeout=wait_seconds)
    assert excinfo.value.rcvd is not None
    assert excinfo.value.rcvd.code == code


def _active_hub() -> RealtimeHub:
    hub = app.state.realtime_hub
    assert isinstance(hub, RealtimeHub)
    return hub


async def _sync_live(ws: Any, match_id: str) -> None:
    """Block until this connection finished replay and streams live events."""
    channel = _channel(match_id)
    assert await _wait_until(lambda: _active_hub().active_matches >= 1)
    assert await _wait_until(lambda: _numsub_is(channel, 1))
    probe = {"type": "match_started", "match_id": match_id, "probe": "sync"}
    await get_redis().publish(channel, json.dumps(probe))
    assert await _recv_json(ws) == probe


async def test_ws_rejects_invalid_params_and_unknown_match(ws_base_url: str) -> None:
    await _expect_close(ws_base_url, CLOSE_POLICY_VIOLATION)
    await _expect_close(_url(ws_base_url, matchId="bad id"), CLOSE_POLICY_VIOLATION)
    await _expect_close(_url(ws_base_url, matchId="x" * 65), CLOSE_POLICY_VIOLATION)
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=-1),
        CLOSE_POLICY_VIOLATION,
    )
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since="not-a-number"),
        CLOSE_POLICY_VIOLATION,
    )
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=2**63),
        CLOSE_POLICY_VIOLATION,
    )
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, ready="yes"),
        CLOSE_POLICY_VIOLATION,
    )
    await _expect_close(
        _url(ws_base_url, matchId="missing-match"), CLOSE_MATCH_NOT_FOUND
    )
    assert await _wait_until(lambda: _active_hub().active_matches == 0)


async def test_ws_authenticates_optional_tokens_fail_closed(
    ws_base_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec()])
    await _drain_outbox()

    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, token="not-a-jwt"),
        CLOSE_UNAUTHENTICATED,
    )
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID),
        CLOSE_UNAUTHENTICATED,
        headers={"Authorization": "Basic not-bearer"},
    )

    user = await create_user_direct(email="ws-fan@example.com")
    token, _ = issue_access_token(user)
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0, token=token),
        proxy=None,
    ) as ws:
        payload = await _recv_json(ws)
        assert payload["type"] == "ball"
        assert payload["seq"] == 1

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0),
        proxy=None,
        additional_headers={"Authorization": f"Bearer {token}"},
    ) as ws:
        payload = await _recv_json(ws)
        assert payload["type"] == "ball"
        assert payload["seq"] == 1

    decoded = decode_access_token(token)
    await revoke_token(get_redis(), jti=decoded.jti, expires_at=decoded.expires_at)
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, token=token),
        CLOSE_UNAUTHENTICATED,
    )

    inactive = await create_user_direct(
        email="ws-inactive@example.com", is_active=False
    )
    inactive_token, _ = issue_access_token(inactive)
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, token=inactive_token),
        CLOSE_UNAUTHENTICATED,
    )

    async def unavailable(_token: str) -> bool:
        raise AuthUnavailableError

    monkeypatch.setattr(websocket_routes, "_authenticate_token", unavailable)
    await _expect_close(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, token=token),
        CLOSE_INTERNAL_ERROR,
    )


async def test_ws_replays_after_since_then_streams_live_balls(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec() for _ in range(3)])
    await _drain_outbox()
    persisted = await _outbox_ball_payloads()
    assert sorted(persisted) == [1, 2, 3]

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=1), proxy=None
    ) as ws:
        assert await _recv_json(ws) == persisted[2]
        assert await _recv_json(ws) == persisted[3]
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.3)

        recorded = await deliver(DeliverySpec())
        assert recorded.seq == 4
        assert await _drain_outbox() == 1
        live = await _recv_json(ws)
        assert live["type"] == "ball"
        assert live["seq"] == 4
        persisted = await _outbox_ball_payloads()
        assert live == persisted[4]

        recorded = await deliver(DeliverySpec())
        assert recorded.seq == 5
        assert await _drain_outbox() == 1
        persisted = await _outbox_ball_payloads()
        assert await _recv_json(ws) == persisted[5]

    assert await _wait_until(lambda: _active_hub().active_matches == 0)
    assert await _wait_until(
        lambda: _numsub_is(_channel(DEMO_MATCH_ID), 0), wait_seconds=2.0
    )

    # Missing since defaults to 0 and replays every persisted ball in order.
    async with connect(_url(ws_base_url, matchId=DEMO_MATCH_ID), proxy=None) as ws:
        replayed = [await _recv_json(ws) for _ in range(5)]
        assert [payload["seq"] for payload in replayed] == [1, 2, 3, 4, 5]
        assert all(payload["type"] == "ball" for payload in replayed)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.3)
    assert await _wait_until(lambda: _active_hub().active_matches == 0)
    assert await _wait_until(
        lambda: _numsub_is(_channel(DEMO_MATCH_ID), 0), wait_seconds=2.0
    )

    # since at the head suppresses history and still receives the next live ball.
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=5), proxy=None
    ) as ws:
        assert await _wait_until(lambda: _active_hub().active_matches == 1)
        assert await _wait_until(lambda: _numsub_is(_channel(DEMO_MATCH_ID), 1))
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.2)
        recorded = await deliver(DeliverySpec())
        assert recorded.seq == 6
        assert await _drain_outbox() == 1
        persisted = await _outbox_ball_payloads()
        payload = await _recv_json(ws)
        assert payload == persisted[6]
    assert await _wait_until(
        lambda: _active_hub().active_matches == 0
        and _numsub_is(_channel(DEMO_MATCH_ID), 0)
    )


async def test_outbox_publisher_to_ws_delivers_lifecycle_and_balls(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    expected = await _outbox_payloads()
    assert [payload["type"] for payload in expected] == [
        "match_started",
        "cycle_started",
        "innings_started",
    ]

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0), proxy=None
    ) as ws:
        await _sync_live(ws, DEMO_MATCH_ID)
        await deliver(DeliverySpec())
        await deliver(DeliverySpec())
        assert await _drain_outbox() == 5

        messages = [await _recv_json(ws) for _ in range(5)]
        assert messages[:3] == expected
        assert [message["type"] for message in messages] == [
            "match_started",
            "cycle_started",
            "innings_started",
            "ball",
            "ball",
        ]
        ball_messages = messages[3:]
        assert [payload["seq"] for payload in ball_messages] == [1, 2]
        assert all(payload["type"] == "ball" for payload in ball_messages)
        assert ball_messages == [
            payload
            for payload in await _outbox_payloads(DEMO_MATCH_ID)
            if payload["type"] == "ball"
        ]


async def test_ws_replay_live_race_is_gap_free_and_deduplicated(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec() for _ in range(80)])
    await _drain_outbox()
    expected_total = 100
    received: list[dict[str, Any]] = []

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0), proxy=None
    ) as ws:

        async def deliver_live() -> None:
            for _ in range(expected_total - 80):
                await deliver(DeliverySpec())
                await _drain_outbox()
                await asyncio.sleep(0.002)

        producer = asyncio.create_task(deliver_live())
        try:
            while len(received) < expected_total:
                received.append(await _recv_json(ws, wait_seconds=5.0))
            await asyncio.wait_for(producer, timeout=10.0)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(ws.recv(), timeout=0.3)
        finally:
            if not producer.done():
                producer.cancel()
                await asyncio.gather(producer, return_exceptions=True)

    persisted = await _outbox_ball_payloads()
    assert len(persisted) == expected_total
    seqs = [payload["seq"] for payload in received]
    assert all(payload["type"] == "ball" for payload in received)
    assert seqs == list(range(1, expected_total + 1))
    assert seqs == sorted(persisted)
    assert received == [persisted[seq] for seq in seqs]


async def test_ws_skips_stale_duplicate_and_malformed_live_events(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec() for _ in range(4)])
    await _drain_outbox()
    channel = _channel(DEMO_MATCH_ID)
    redis = get_redis()

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=4), proxy=None
    ) as ws:
        await _sync_live(ws, DEMO_MATCH_ID)

        recorded = await deliver(DeliverySpec())
        assert recorded.seq == 5
        persisted = await _outbox_ball_payloads()
        payload_five = persisted[5]
        for malformed in (
            "not-json",
            json.dumps({"type": "ball"}),
            json.dumps({"type": "ball", "seq": "5"}),
            json.dumps({"type": "ball", "seq": 0}),
            json.dumps({"type": ""}),
        ):
            await redis.publish(channel, malformed)
        encoded_five = json.dumps(payload_five)
        await redis.publish(channel, encoded_five)
        await redis.publish(channel, encoded_five)
        await redis.publish(channel, json.dumps(persisted[4]))
        await redis.publish(channel, encoded_five)

        message = await _recv_json(ws)
        assert message == payload_five
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.4)

        recorded = await deliver(DeliverySpec())
        assert recorded.seq == 6
        persisted = await _outbox_ball_payloads()
        encoded_six = json.dumps(persisted[6])
        await redis.publish(channel, encoded_six)
        await redis.publish(channel, encoded_five)
        await redis.publish(channel, encoded_six)
        assert await _recv_json(ws) == persisted[6]
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.4)


async def test_ws_closes_with_retry_later_when_live_buffer_overflowed(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await _drain_outbox()
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0), proxy=None
    ) as ws:
        hub = _active_hub()
        assert await _wait_until(lambda: hub.active_matches == 1)
        subscription = hub._subscriptions[DEMO_MATCH_ID]
        subscribers = list(subscription.subscribers)
        assert len(subscribers) == 1
        subscribers[0].overflowed = True
        subscribers[0].wakeup.set()
        with pytest.raises(ConnectionClosed) as excinfo:
            await asyncio.wait_for(ws.recv(), timeout=1.5)
        assert excinfo.value.rcvd is not None
        assert excinfo.value.rcvd.code == CLOSE_TRY_AGAIN_LATER
    assert await _wait_until(lambda: _active_hub().active_matches == 0)


async def test_hub_shares_subscription_fans_out_and_unsubscribes() -> None:
    hub = _new_hub(get_redis(), buffer_limit=10)
    channel = _channel("hub-match")
    try:
        first = await hub.subscribe("hub-match")
        second = await hub.subscribe("hub-match")
        assert hub.active_matches == 1
        assert await _numsub(channel) == 1

        events = [
            {"type": "ball", "match_id": "hub-match", "seq": 1},
            {"type": "innings_completed", "match_id": "hub-match"},
        ]
        for event in events:
            await get_redis().publish(channel, json.dumps(event))

        assert await _wait_until(
            lambda: first.queue.qsize() == 2 and second.queue.qsize() == 2
        )
        assert [first.queue.get_nowait() for _ in range(2)] == events
        assert [second.queue.get_nowait() for _ in range(2)] == events

        # Malformed Redis payloads are dropped and never fan out.
        for invalid in (
            "not-json",
            json.dumps(["not", "a", "dict"]),
            json.dumps({"type": "ball"}),
            json.dumps({"type": "ball", "seq": 0}),
            json.dumps({"type": "ball", "seq": True}),
        ):
            await get_redis().publish(channel, invalid)
        await asyncio.sleep(0.15)
        assert first.queue.empty()
        assert second.queue.empty()
        assert not first.overflowed and not second.overflowed
        assert not first.failed and not second.failed

        await hub.unsubscribe("hub-match", first)
        assert hub.active_matches == 1
        assert await _numsub(channel) == 1
        await hub.unsubscribe("hub-match", second)
        assert hub.active_matches == 0
        assert await _wait_until(lambda: _numsub_is(channel, 0))
    finally:
        await hub.close()


async def test_hub_fans_out_across_two_process_hubs() -> None:
    first_hub = _new_hub(get_redis(), buffer_limit=5)
    second_hub = _new_hub(get_redis(), buffer_limit=5)
    channel = _channel("multi-hub")
    try:
        first = await first_hub.subscribe("multi-hub")
        second = await second_hub.subscribe("multi-hub")
        # Each API process holds its own Redis subscription for the match.
        assert await _numsub(channel) == 2
        event = {"type": "ball", "match_id": "multi-hub", "seq": 7}
        await get_redis().publish(channel, json.dumps(event))
        assert await _wait_until(
            lambda: first.queue.qsize() == 1 and second.queue.qsize() == 1
        )
        assert first.queue.get_nowait() == event
        assert second.queue.get_nowait() == event
    finally:
        await first_hub.close()
        await second_hub.close()
    assert await _wait_until(lambda: _numsub_is(channel, 0))


async def test_ws_opt_in_stream_ready_marks_end_of_replay(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await deliver_sequence([DeliverySpec() for _ in range(3)])
    await _drain_outbox()
    persisted = await _outbox_ball_payloads()

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=1, ready=1), proxy=None
    ) as ws:
        assert await _recv_json(ws) == persisted[2]
        assert await _recv_json(ws) == persisted[3]
        assert await _recv_json(ws) == {
            "type": "stream_ready",
            "match_id": DEMO_MATCH_ID,
            "since": 1,
            "last_seq": 3,
        }
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.25)

        assert await deliver(DeliverySpec())  # seq 4
        assert await _drain_outbox() == 1
        persisted = await _outbox_ball_payloads()
        assert await _recv_json(ws) == persisted[4]

    # At the head the marker arrives immediately and still precedes live balls.
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=4, ready=1), proxy=None
    ) as ws:
        assert await _recv_json(ws) == {
            "type": "stream_ready",
            "match_id": DEMO_MATCH_ID,
            "since": 4,
            "last_seq": 4,
        }
        assert await deliver(DeliverySpec())  # seq 5
        assert await _drain_outbox() == 1
        persisted = await _outbox_ball_payloads()
        assert await _recv_json(ws) == persisted[5]

    # Phase 3 wire format without ready=1 receives no extra marker frame.
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=4), proxy=None
    ) as ws:
        assert await _recv_json(ws) == persisted[5]
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.25)


class _RedisProxy:
    """Controllable TCP proxy in front of the real test Redis server."""

    def __init__(self, upstream_host: str, upstream_port: int) -> None:
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self.available = True
        self.port: int | None = None
        self._server: asyncio.AbstractServer | None = None
        self._pairs: set[tuple[asyncio.StreamWriter, asyncio.StreamWriter]] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, "127.0.0.1", 0, limit=2**20
        )
        self.port = self._server.sockets[0].getsockname()[1]

    async def _handle(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        if not self.available:
            writer.close()
            return
        try:
            up_reader, up_writer = await asyncio.open_connection(
                self.upstream_host, self.upstream_port
            )
        except OSError:
            writer.close()
            return
        if not self.available:
            up_writer.close()
            writer.close()
            return
        pair = (writer, up_writer)
        self._pairs.add(pair)

        async def pipe(
            source: asyncio.StreamReader, target: asyncio.StreamWriter
        ) -> None:
            try:
                while True:
                    chunk = await source.read(65536)
                    if not chunk:
                        break
                    target.write(chunk)
                    await target.drain()
            except (ConnectionError, OSError, asyncio.CancelledError):
                pass
            finally:
                try:
                    target.close()
                except Exception:
                    pass

        try:
            await asyncio.gather(
                pipe(reader, up_writer),
                pipe(up_reader, writer),
                return_exceptions=True,
            )
        finally:
            self._pairs.discard(pair)
            for stream_writer in (writer, up_writer):
                try:
                    stream_writer.close()
                except Exception:
                    pass

    async def outage(self) -> None:
        self.available = False
        pairs = list(self._pairs)
        self._pairs.clear()
        for pair in pairs:
            for stream_writer in pair:
                stream_writer.close()
        await asyncio.sleep(0.05)

    def restore(self) -> None:
        self.available = True

    async def close(self) -> None:
        self.available = False
        pairs = list(self._pairs)
        self._pairs.clear()
        for pair in pairs:
            for stream_writer in pair:
                stream_writer.close()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


def _redis_upstream() -> tuple[str, int]:
    raw = os.environ.get("TEST_REDIS_URL", "redis://localhost:56379/15")
    parsed = urllib.parse.urlparse(raw)
    return parsed.hostname or "127.0.0.1", parsed.port or 6379


async def test_redis_outage_interrupts_ws_then_reconnect_replays_without_gaps(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    first = await deliver(DeliverySpec(batter_runs=4))
    second = await deliver(DeliverySpec(batter_runs=1))
    assert (first.seq, second.seq) == (1, 2)

    host, port = _redis_upstream()
    proxy = _RedisProxy(host, port)
    await proxy.start()
    assert proxy.port is not None
    proxied_redis = Redis.from_url(
        f"redis://127.0.0.1:{proxy.port}/15",
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=2,
    )
    hub = _new_hub(proxied_redis)
    publisher = OutboxPublisher(
        session_factory=get_session_factory(),
        redis=proxied_redis,
        settings=get_settings().model_copy(update={"outbox_batch_size": 500}),
    )
    original_hub = app.state.realtime_hub
    app.state.realtime_hub = hub
    live_seen: list[int] = []
    replayed_live: list[int] = []
    try:
        # Drain initial lifecycle + balls 1-2 into Redis through the proxy.
        while await publisher.publish_one_batch():
            pass

        async with connect(
            _url(
                ws_base_url,
                matchId=DEMO_MATCH_ID,
                since=2,
                ready=1,
            ),
            proxy=None,
        ) as ws:
            assert await _recv_json(ws) == {
                "type": "stream_ready",
                "match_id": DEMO_MATCH_ID,
                "since": 2,
                "last_seq": 2,
            }
            third = await deliver(DeliverySpec(batter_runs=6))
            assert third.seq == 3
            assert await publisher.publish_one_batch() == 1
            third_payload = (await _outbox_ball_payloads())[3]
            assert await _recv_json(ws) == third_payload
            live_seen.append(third_payload["seq"])

            # Redis becomes unavailable: the confirmed live subscription fails
            # and the open socket is closed with 1011 (never left claiming live).
            await proxy.outage()
            with pytest.raises(ConnectionClosed) as excinfo:
                await asyncio.wait_for(ws.recv(), timeout=4.0)
            assert excinfo.value.rcvd is not None
            assert excinfo.value.rcvd.code == CLOSE_INTERNAL_ERROR
            assert await _wait_until(lambda: hub.active_matches == 0, wait_seconds=3.0)

        # New connections fail closed while Redis is down.
        await _expect_close(
            _url(ws_base_url, matchId=DEMO_MATCH_ID, since=3, ready=1),
            CLOSE_INTERNAL_ERROR,
        )

        # Deliveries persist to PostgreSQL while Redis is unavailable. The
        # publisher fails and rolls back its published_at marks.
        fourth = await deliver(DeliverySpec(batter_runs=2))
        fifth = await deliver(DeliverySpec(extra_type="wide", extra_runs=1))
        assert (fourth.seq, fifth.seq) == (4, 5)
        with pytest.raises(RedisError):
            await publisher.publish_one_batch()
        async with get_session_factory()() as session:
            unpublished = list(
                await session.scalars(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.match_id == DEMO_MATCH_ID,
                        OutboxEvent.event_type == "ball",
                        OutboxEvent.seq.in_([4, 5]),
                    )
                    .order_by(OutboxEvent.seq)
                )
            )
            assert [row.seq for row in unpublished] == [4, 5]
            assert all(row.published_at is None for row in unpublished)

        # Redis recovers. A client reconnecting with its last applied seq gets
        # persisted balls 4-5 replayed in order, then resumes live at seq 6.
        proxy.restore()
        async with connect(
            _url(
                ws_base_url,
                matchId=DEMO_MATCH_ID,
                since=3,
                ready=1,
            ),
            proxy=None,
        ) as ws:
            persisted = await _outbox_ball_payloads()
            assert await _recv_json(ws) == persisted[4]
            assert await _recv_json(ws) == persisted[5]
            assert await _recv_json(ws) == {
                "type": "stream_ready",
                "match_id": DEMO_MATCH_ID,
                "since": 3,
                "last_seq": 5,
            }
            replayed_live.extend([4, 5])

            # Publishing the outage backlog now reaches the live channel, but
            # the server suppresses seq <= last_seq as duplicates.
            assert await publisher.publish_one_batch() == 2
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(ws.recv(), timeout=0.3)

            sixth = await deliver(DeliverySpec(batter_runs=3))
            assert sixth.seq == 6
            assert await publisher.publish_one_batch() == 1
            persisted = await _outbox_ball_payloads()
            assert await _recv_json(ws) == persisted[6]
            replayed_live.append(persisted[6]["seq"])
    finally:
        proxy.restore()
        app.state.realtime_hub = original_hub
        await hub.close()
        await proxied_redis.aclose()
        await proxy.close()

    # Combined pre-outage live + post-reconnect replay/live: no loss, no
    # duplicates, strict ascending order across the outage boundary.
    assert live_seen + replayed_live == [3, 4, 5, 6]

    async with get_session_factory()() as session:
        balls = list(
            await session.scalars(
                select(Ball).where(Ball.match_id == DEMO_MATCH_ID).order_by(Ball.seq)
            )
        )
        assert [ball.seq for ball in balls] == [1, 2, 3, 4, 5, 6]
        teams = list(
            await session.scalars(
                select(Team)
                .options(selectinload(Team.players))
                .where(Team.match_id == DEMO_MATCH_ID)
                .order_by(Team.display_order)
            )
        )
        innings = await session.scalar(
            select(Innings).where(
                Innings.cycle_id == balls[0].cycle_id,
                Innings.innings_number == 1,
            )
        )
        assert innings is not None
        reference = replay_innings_reference(
            innings_number=1,
            balls=balls,
            batting_players=teams[0].players,
            bowling_players=teams[1].players,
            target=None,
            status="in_progress",
        )
        assert innings.total_runs == reference["total_runs"]
        assert innings.wickets == reference["wickets"]
        assert innings.legal_balls == reference["legal_balls"]
        assert innings.current_striker_id == reference["striker_id"]
        assert innings.non_striker_id == reference["non_striker_id"]
        assert innings.current_bowler_id == reference["bowler_id"]
        outbox_balls = list(
            await session.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.match_id == DEMO_MATCH_ID,
                    OutboxEvent.event_type == "ball",
                )
                .order_by(OutboxEvent.seq)
            )
        )
        assert [row.seq for row in outbox_balls] == [1, 2, 3, 4, 5, 6]
        assert all(row.published_at is not None for row in outbox_balls)


async def test_hub_overflow_and_subscribe_failure_cleanup() -> None:
    hub = _new_hub(get_redis(), buffer_limit=2)
    channel = _channel("small-buffer")
    try:
        subscriber = await hub.subscribe("small-buffer")
        for seq in (1, 2, 3):
            await get_redis().publish(
                channel,
                json.dumps({"type": "ball", "seq": seq}),
            )
        assert await _wait_until(lambda: subscriber.overflowed)
        assert subscriber.wakeup.is_set()
        assert subscriber.queue.qsize() == 2
        assert not subscriber.failed
        await hub.unsubscribe("small-buffer", subscriber)
        assert await _wait_until(lambda: _numsub_is(channel, 0))
    finally:
        await hub.close()

    unreachable = Redis.from_url(
        "redis://127.0.0.1:1/0",
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
    )
    failed_hub = _new_hub(unreachable, buffer_limit=2)
    try:
        with pytest.raises(RedisError):
            await failed_hub.subscribe("no-redis")
        assert failed_hub.active_matches == 0
    finally:
        await failed_hub.close()
        await unreachable.aclose()


async def test_ws_delivers_chat_and_leaderboard_and_replays_balls_only(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    _, headers = await make_fan(name="Realtime Fan")
    # Complete over 1 before connecting; without predictions there is no
    # leaderboard event, only ball seq 1..6.
    await deliver_sequence([DeliverySpec() for _ in range(6)])
    await _drain_outbox()

    provider = ScriptedModerationProvider()
    with moderation_provider(provider):
        async with connect(
            _url(ws_base_url, matchId=DEMO_MATCH_ID, since=6), proxy=None
        ) as ws:
            await _sync_live(ws, DEMO_MATCH_ID)
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                chat_response = await ac.post(
                    f"/api/matches/{DEMO_MATCH_ID}/chat",
                    json={"text": "What an over!"},
                    headers=headers,
                )
                assert chat_response.status_code == 200, chat_response.text
                chat = chat_response.json()
                assert provider.calls == ["What an over!"]
                assert await _drain_outbox() == 1
                live_chat = await _recv_json(ws)
                assert live_chat == {"type": "chat", "message": chat}
                assert (await _outbox_payloads())[-1] == live_chat

                prediction = await ac.post(
                    f"/api/matches/{DEMO_MATCH_ID}/predictions",
                    json={"innings": 1, "over": 2, "bucket": "0-5"},
                    headers=headers,
                )
                assert prediction.status_code == 200, prediction.text
                await deliver_sequence([DeliverySpec() for _ in range(6)])
                assert await _drain_outbox() == 7  # Six balls + leaderboard.

                live_events = [await _recv_json(ws) for _ in range(7)]
                assert [event["type"] for event in live_events] == [
                    *(["ball"] * 6),
                    "leaderboard",
                ]
                assert [event["seq"] for event in live_events[:6]] == list(range(7, 13))
                assert live_events[-1] == {
                    "type": "leaderboard",
                    "match_id": DEMO_MATCH_ID,
                }
                persisted_balls = await _outbox_ball_payloads()
                assert live_events[:6] == [persisted_balls[seq] for seq in range(7, 13)]
                assert (await _outbox_payloads())[-1] == live_events[-1]
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(ws.recv(), timeout=0.3)

                board = await ac.get(
                    f"/api/matches/{DEMO_MATCH_ID}/leaderboard", headers=headers
                )
                assert board.status_code == 200
                assert board.json()["entries"][0]["total_points"] == 10

    # Reconnect with since=0 and ready=1: replay contains every persisted ball
    # and no chat/leaderboard events; history is recovered through REST.
    persisted_balls = await _outbox_ball_payloads()
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0, ready=1), proxy=None
    ) as ws:
        replayed: list[dict[str, Any]] = []
        while True:
            event = await _recv_json(ws)
            if event["type"] == "stream_ready":
                ready_event = event
                break
            replayed.append(event)
        assert [event["type"] for event in replayed] == ["ball"] * 12
        assert [event["seq"] for event in replayed] == list(range(1, 13))
        assert replayed == [persisted_balls[seq] for seq in range(1, 13)]
        assert ready_event["last_seq"] == 12
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.3)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        history = await ac.get(f"/api/matches/{DEMO_MATCH_ID}/chat")
        assert history.status_code == 200
        assert [item["id"] for item in history.json()["messages"]] == [chat["id"]]


async def test_ws_delivers_live_commentary_and_summary_but_replays_balls_only(
    ws_base_url: str,
) -> None:
    await initialize_demo()
    await _drain_outbox()  # Lifecycle events; no live client connected yet.
    provider = ScriptedGroundedProvider()
    worker = make_worker(provider)

    first = await deliver(DeliverySpec(batter_runs=4))
    assert await process_all_jobs(worker) == 1
    assert await _drain_outbox() == 2  # Ball + commentary.

    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0, ready=1), proxy=None
    ) as ws:
        replayed: list[dict[str, Any]] = []
        while True:
            event = await _recv_json(ws)
            if event["type"] == "stream_ready":
                ready_event = event
                break
            replayed.append(event)
        assert [item["type"] for item in replayed] == ["ball"]
        assert replayed[0]["seq"] == first.seq
        assert ready_event["last_seq"] == 1

        # A new ball and its worker commentary arrive live as separate frames.
        second = await deliver(DeliverySpec())
        assert await process_all_jobs(worker) == 1
        assert await _drain_outbox() == 2
        ball_event = await _recv_json(ws)
        commentary_event = await _recv_json(ws)
        assert ball_event["type"] == "ball"
        assert ball_event["seq"] == second.seq
        assert commentary_event["type"] == "commentary"
        assert commentary_event["match_id"] == DEMO_MATCH_ID
        assert commentary_event["ball_id"] == str(second.ball_id)
        assert commentary_event["seq"] == second.seq
        assert commentary_event["provider"] == "gemini"
        assert commentary_event["model"] == "scripted-gemini"
        assert commentary_event["is_fallback"] is False
        assert commentary_event["text"] == (
            "Arjun Mehta faced Manoj Kulkarni for 0 run(s); "
            "Mumbai Mavericks are 4/0 after 0.2 overs."
        )
        assert (await _outbox_payloads())[-1] == commentary_event

        # Complete the first innings: every new ball, commentary and the
        # innings summary stream live in outbox order.
        await deliver_sequence([DeliverySpec() for _ in range(118)])
        assert await process_all_jobs(worker) == 119  # 118 commentary + summary.
        # 118 balls + 118 commentary + summary + innings_completed/started.
        assert await _drain_outbox() == 239
        live_events = [await _recv_json(ws) for _ in range(239)]
        types = [item["type"] for item in live_events]
        assert types.count("ball") == 118
        assert types.count("commentary") == 118
        assert types.count("innings_summary") == 1
        assert types.count("innings_completed") == 1
        assert types.count("innings_started") == 1
        assert [item["seq"] for item in live_events if item["type"] == "ball"] == list(
            range(3, 121)
        )
        summary_event = next(
            item for item in live_events if item["type"] == "innings_summary"
        )
        assert summary_event["match_id"] == DEMO_MATCH_ID
        assert summary_event["innings_number"] == 1
        assert summary_event["provider"] == "gemini"
        assert summary_event["model"] == "scripted-gemini"
        assert summary_event["is_fallback"] is False
        assert len(summary_event["highlights"]) == 3
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.3)

    # Replay remains balls-only: AI history is recovered through REST.
    persisted_balls = await _outbox_ball_payloads()
    async with connect(
        _url(ws_base_url, matchId=DEMO_MATCH_ID, since=0, ready=1), proxy=None
    ) as ws:
        replayed_after: list[dict[str, Any]] = []
        while True:
            event = await _recv_json(ws)
            if event["type"] == "stream_ready":
                ready_event = event
                break
            replayed_after.append(event)
        assert [item["type"] for item in replayed_after] == ["ball"] * 120
        assert [item["seq"] for item in replayed_after] == list(range(1, 121))
        assert replayed_after == [persisted_balls[seq] for seq in range(1, 121)]
        assert ready_event["last_seq"] == 120
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), timeout=0.3)
