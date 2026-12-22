"""WebSocket live match feed with server-side replay and client de-duplication.

Connection order is fixed to close the replay/live race:

1. validate parameters and authenticate an optional access token;
2. subscribe to the match's Redis channel and buffer live events;
3. replay persisted ball events from PostgreSQL with ``seq > since``;
4. drain the buffered events and stream live, skipping ``seq <= last_seq``.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import TokenError, decode_access_token
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.models.match import Match
from app.models.scoring import OutboxEvent
from app.models.user import User
from app.realtime.hub import RealtimeHub, Subscriber
from app.services.auth_service import RevocationUnavailable, is_token_revoked
from app.services.scoring_service import MatchNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter()

# Match ids are part of the Redis channel name, so keep them to a safe alphabet.
_MATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_SEQ = 2**63 - 1

CLOSE_POLICY_VIOLATION = 4400
CLOSE_UNAUTHENTICATED = 4401
CLOSE_MATCH_NOT_FOUND = 4404
CLOSE_TRY_AGAIN_LATER = 1013
CLOSE_INTERNAL_ERROR = 1011


class AuthUnavailableError(RuntimeError):
    """Authentication could not be verified (fail closed)."""


async def load_replay_events(
    session_factory: async_sessionmaker[AsyncSession],
    match_id: str,
    since: int,
) -> list[dict[str, Any]]:
    """Load persisted ball event payloads with ``seq > since`` in order.

    Ball events are stored in the transactional outbox atomically with the ball
    and projection update, and carry the exact wire payload published live.
    """
    async with session_factory() as session:
        exists = await session.scalar(select(Match.id).where(Match.id == match_id))
        if exists is None:
            raise MatchNotFoundError(match_id)
        rows = await session.scalars(
            select(OutboxEvent.payload)
            .where(
                OutboxEvent.match_id == match_id,
                OutboxEvent.event_type == "ball",
                OutboxEvent.seq > since,
            )
            .order_by(OutboxEvent.seq)
        )
        return [dict(payload) for payload in rows]


def _extract_token(websocket: WebSocket) -> tuple[bool, str | None]:
    """Return ``(provided, token)`` from the Authorization header or query.

    A malformed Authorization header counts as a provided-but-invalid token.
    """
    header = websocket.headers.get("authorization")
    if header is not None:
        scheme, _, credentials = header.partition(" ")
        if scheme.lower() != "bearer" or not credentials.strip():
            return True, ""
        return True, credentials.strip()
    token = websocket.query_params.get("token") or websocket.query_params.get(
        "access_token"
    )
    if token:
        return True, token
    return False, None


async def _authenticate_token(token: str) -> bool:
    """Validate an optional access token exactly like a REST authenticated call."""
    try:
        payload = decode_access_token(token)
    except TokenError:
        return False
    try:
        revoked = await is_token_revoked(get_redis(), jti=payload.jti)
    except RevocationUnavailable as exc:
        raise AuthUnavailableError from exc
    if revoked:
        return False
    try:
        async with get_session_factory()() as session:
            user = await session.get(User, payload.user_id)
    except Exception as exc:
        raise AuthUnavailableError from exc
    return user is not None and user.is_active


async def _safe_close(websocket: WebSocket, code: int, reason: str) -> None:
    try:
        await websocket.close(code=code, reason=reason)
    except (WebSocketDisconnect, RuntimeError):
        pass


async def _watch_disconnect(websocket: WebSocket, disconnected: asyncio.Event) -> None:
    """Detect client disconnects while the live loop is idle."""
    try:
        while not disconnected.is_set():
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                disconnected.set()
                return
    except asyncio.CancelledError:
        raise
    except Exception:
        disconnected.set()


def _parse_since(raw: str | None) -> int | None:
    if raw is None:
        return 0
    try:
        value = int(raw)
    except ValueError:
        return None
    if value < 0 or value > _MAX_SEQ:
        return None
    return value


def _parse_ready(raw: str | None) -> bool | None:
    """Opt-in ``stream_ready`` marker; absent means the Phase 3 wire format."""
    if raw is None or raw == "0":
        return False
    if raw == "1":
        return True
    return None


async def _next_live_event(
    subscriber: Subscriber,
    disconnected: asyncio.Event,
) -> dict[str, Any] | None:
    """Wait for a queued event without cancelling a pending queue read.

    Racing ``queue.get()`` against ``asyncio.wait_for`` can drop an event when
    the timeout fires at the same instant an item is enqueued. Instead wait for
    the queue, a disconnect, or the hub's failure/overflow wakeup signal.
    """
    queue_task = asyncio.create_task(subscriber.queue.get())
    wake_task = asyncio.create_task(subscriber.wakeup.wait())
    disconnect_task = asyncio.create_task(disconnected.wait())
    tasks = (queue_task, wake_task, disconnect_task)
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    for pending_task in pending:
        pending_task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    if disconnected.is_set() or not queue_task.done() or queue_task.cancelled():
        return None
    return queue_task.result()


async def _send_live_event(
    websocket: WebSocket,
    subscriber: Subscriber,
    event: dict[str, Any],
    last_seq: int,
) -> int:
    if subscriber.failed:
        raise ConnectionError("Live subscription failed")
    if event.get("type") == "ball":
        seq = event.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            return last_seq
        if seq <= last_seq:
            return last_seq
        await websocket.send_json(event)
        return seq
    await websocket.send_json(event)
    return last_seq


@router.websocket("/ws")
async def match_live_feed(websocket: WebSocket) -> None:
    await websocket.accept()

    match_id = websocket.query_params.get("matchId")
    since = _parse_since(websocket.query_params.get("since"))
    ready = _parse_ready(websocket.query_params.get("ready"))
    if (
        match_id is None
        or not _MATCH_ID_RE.fullmatch(match_id)
        or since is None
        or ready is None
    ):
        await _safe_close(
            websocket, CLOSE_POLICY_VIOLATION, "matchId, since or ready is invalid"
        )
        return

    token_provided, token = _extract_token(websocket)
    if token_provided:
        assert token is not None
        try:
            authenticated = await _authenticate_token(token)
        except AuthUnavailableError:
            logger.warning(
                "WebSocket authentication unavailable for match %s", match_id
            )
            await _safe_close(
                websocket,
                CLOSE_INTERNAL_ERROR,
                "Authentication temporarily unavailable",
            )
            return
        if not authenticated:
            await _safe_close(
                websocket, CLOSE_UNAUTHENTICATED, "Invalid or revoked token"
            )
            return

    hub: RealtimeHub = websocket.app.state.realtime_hub
    try:
        subscriber = await hub.subscribe(match_id)
    except RedisError:
        logger.warning("WebSocket live subscription unavailable for match %s", match_id)
        await _safe_close(
            websocket, CLOSE_INTERNAL_ERROR, "Live updates temporarily unavailable"
        )
        return
    except Exception:
        logger.exception("WebSocket live subscription error for match %s", match_id)
        await _safe_close(
            websocket, CLOSE_INTERNAL_ERROR, "Live updates temporarily unavailable"
        )
        return

    disconnected = asyncio.Event()
    watcher = asyncio.create_task(
        _watch_disconnect(websocket, disconnected),
        name=f"ws-disconnect-{match_id}",
    )
    last_seq = since
    try:
        try:
            replay = await load_replay_events(get_session_factory(), match_id, since)
        except MatchNotFoundError:
            await _safe_close(websocket, CLOSE_MATCH_NOT_FOUND, "Match not found")
            return
        except Exception:
            logger.exception("WebSocket replay failed for match %s", match_id)
            await _safe_close(
                websocket, CLOSE_INTERNAL_ERROR, "Replay temporarily unavailable"
            )
            return

        for replayed_event in replay:
            if disconnected.is_set():
                return
            await websocket.send_json(replayed_event)
            seq = replayed_event.get("seq")
            if isinstance(seq, int) and not isinstance(seq, bool) and seq > last_seq:
                last_seq = seq

        if ready:
            # Subscription is confirmed and replay is complete. Clients that
            # opt in wait for this marker before claiming the feed is live;
            # older clients never receive an extra frame.
            await websocket.send_json(
                {
                    "type": "stream_ready",
                    "match_id": match_id,
                    "since": since,
                    "last_seq": last_seq,
                }
            )

        # The queue already holds events received during replay; process them in
        # order and then continue live. Replayed duplicates have seq <= last_seq.
        while not disconnected.is_set():
            if subscriber.failed:
                await _safe_close(
                    websocket, CLOSE_INTERNAL_ERROR, "Live updates interrupted"
                )
                return
            if subscriber.overflowed:
                await _safe_close(
                    websocket,
                    CLOSE_TRY_AGAIN_LATER,
                    "Live buffer overflow; reconnect with since",
                )
                return
            event = await _next_live_event(subscriber, disconnected)
            if disconnected.is_set():
                return
            if event is None:
                continue
            try:
                last_seq = await _send_live_event(
                    websocket, subscriber, event, last_seq
                )
            except ConnectionError:
                await _safe_close(
                    websocket, CLOSE_INTERNAL_ERROR, "Live updates interrupted"
                )
                return
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        disconnected.set()
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        await hub.unsubscribe(match_id, subscriber)
