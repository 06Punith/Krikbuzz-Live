"""Integration tests for moderated, rate-limited persistent fan chat."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from redis.exceptions import RedisError
from sqlalchemy import func, select

from app.ai.moderation import (
    GeminiModerationProvider,
    ModerationProviderError,
)
from app.db.redis import get_redis
from app.db.session import get_session_factory
from app.main import app
from app.models.engagement import ChatMessage
from app.models.match import Match, MatchCycle
from app.models.scoring import OutboxEvent
from app.models.user import User
from app.schemas.engagement import ChatMessageItem
from app.services import chat_service
from app.simulator.demo_data import DEMO_MATCH_ID
from tests.cricket_helpers import initialize_demo
from tests.engagement_helpers import (
    REJECT_DECISION,
    ScriptedModerationProvider,
    make_fan,
    moderation_provider,
)


async def _chat_rows() -> list[ChatMessage]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(ChatMessage).order_by(ChatMessage.created_at, ChatMessage.id)
            )
        )
        session.expunge_all()
        return rows


async def _outbox_events(event_type: str | None = None) -> list[OutboxEvent]:
    async with get_session_factory()() as session:
        query = select(OutboxEvent).order_by(OutboxEvent.id)
        query = query.where(OutboxEvent.match_id == DEMO_MATCH_ID)
        if event_type is not None:
            query = query.where(OutboxEvent.event_type == event_type)
        rows = list(await session.scalars(query))
        session.expunge_all()
        return rows


async def _live_cycle_id(match_id: str = DEMO_MATCH_ID) -> uuid.UUID:
    async with get_session_factory()() as session:
        cycle_id = await session.scalar(
            select(MatchCycle.id)
            .where(MatchCycle.match_id == match_id, MatchCycle.status == "live")
            .order_by(MatchCycle.cycle_number.desc())
            .limit(1)
        )
        assert cycle_id is not None
        return cycle_id


async def _post_chat(
    client: AsyncClient,
    headers: dict[str, str],
    text: Any,
    *,
    match_id: str = DEMO_MATCH_ID,
    extra: dict[str, Any] | None = None,
) -> Any:
    payload: dict[str, Any] = {"text": text}
    if extra:
        payload.update(extra)
    return await client.post(
        f"/api/matches/{match_id}/chat", json=payload, headers=headers
    )


async def test_chat_auth_validation_sanitization_snapshot_and_outbox(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan, headers = await make_fan(name="Chat Fan")
    provider = ScriptedModerationProvider()

    with moderation_provider(provider):
        unauth = await client.post(
            f"/api/matches/{DEMO_MATCH_ID}/chat", json={"text": "hello"}
        )
        assert unauth.status_code == 401

        unknown = await _post_chat(client, headers, "hello", match_id="unknown-match")
        assert unknown.status_code == 404
        assert provider.calls == []
        assert await get_redis().exists(f"rl:chat:{fan.id}") == 0

        for bad in (
            {"text": ""},
            {"text": " \n\t "},
            {"text": "x" * 281},
            {"text": 123},
            {"text": None},
            {},
        ):
            response = await client.post(
                f"/api/matches/{DEMO_MATCH_ID}/chat",
                json=bad,
                headers=headers,
            )
            assert response.status_code == 422, bad
        assert provider.calls == []
        assert await _chat_rows() == []
        assert await _outbox_events("chat") == []

        accepted = await _post_chat(
            client,
            headers,
            "  Hello\tworld\n<script>alert(1)</script>\x07  ",
            extra={
                "user_id": "00000000-0000-0000-0000-000000000000",
                "display_name": "Impostor",
                "user": {"name": "Impostor"},
                "match_id": "other",
            },
        )
        assert accepted.status_code == 200, accepted.text
        message = accepted.json()
        expected_text = "Hello world <script>alert(1)</script>"
        assert set(message) == {"id", "match_id", "user", "text", "created_at"}
        assert message["match_id"] == DEMO_MATCH_ID
        assert message["user"] == {"name": "Chat Fan"}
        assert message["text"] == expected_text
        assert provider.calls == [expected_text]

        rows = await _chat_rows()
        assert len(rows) == 1
        row = rows[0]
        assert str(row.id) == message["id"]
        assert row.user_id == fan.id
        assert row.display_name == "Chat Fan"
        assert row.text == expected_text
        assert row.moderation_status == "accepted"
        assert row.moderation_category == "cricket"
        assert row.moderation_reason == "Normal cricket discussion."

        chat_events = await _outbox_events("chat")
        assert len(chat_events) == 1
        event = chat_events[0]
        assert event.cycle_id == await _live_cycle_id()
        assert event.payload == {"type": "chat", "message": message}
        assert set(event.payload["message"]) == {
            "id",
            "match_id",
            "user",
            "text",
            "created_at",
        }
        assert ChatMessageItem.model_validate(event.payload["message"]).text == (
            expected_text
        )

        history = await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat")
        assert history.status_code == 200
        history_body = history.json()
        assert history_body["limit"] == 50
        assert history_body["has_more"] is False
        assert history_body["messages"] == [message]

        # The stored display name is a snapshot; renaming the account does not
        # rewrite older messages, while new messages use the new server name.
        async with get_session_factory()() as session:
            async with session.begin():
                user = await session.get(User, fan.id)
                assert user is not None
                user.name = "Renamed Fan"
        second = await _post_chat(client, headers, "Second message")
        assert second.status_code == 200
        assert second.json()["user"] == {"name": "Renamed Fan"}

        history_after = (await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat")).json()[
            "messages"
        ]
        assert [item["user"]["name"] for item in history_after] == [
            "Chat Fan",
            "Renamed Fan",
        ]
        assert [item["text"] for item in history_after] == [
            expected_text,
            "Second message",
        ]


async def test_chat_accepts_exactly_280_chars_and_rejects_281(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    _, headers = await make_fan(name="Long Fan")
    provider = ScriptedModerationProvider()
    with moderation_provider(provider):
        too_long = await _post_chat(client, headers, "x" * 281)
        assert too_long.status_code == 422
        assert provider.calls == []
        exact = await _post_chat(client, headers, "y" * 280)
        assert exact.status_code == 200
        assert len(exact.json()["text"]) == 280


async def test_moderation_rejection_422_consumes_rate_limit_slots(
    client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await initialize_demo()
    fan, headers = await make_fan(name="Rejected Fan")
    provider = ScriptedModerationProvider(lambda _text: REJECT_DECISION)
    secret_phrase = "abusive-secret-phrase-123"

    with moderation_provider(provider):
        for index in range(5):
            response = await _post_chat(client, headers, f"{secret_phrase} {index}")
            assert response.status_code == 422
            assert "abuse" in response.json()["detail"]
        assert len(provider.calls) == 5
        assert secret_phrase not in caplog.text

        blocked = await _post_chat(client, headers, f"{secret_phrase} sixth")
        assert blocked.status_code == 429
        retry_after = blocked.headers["retry-after"]
        assert retry_after.isdigit()
        assert 1 <= int(retry_after) <= 10
        # The limiter runs before moderation, so the 6th attempt never reached
        # the provider and no rejected attempt was persisted or broadcast.
        assert len(provider.calls) == 5
        assert await _chat_rows() == []
        assert await _outbox_events("chat") == []
        assert secret_phrase not in caplog.text
        assert await get_redis().zcard(f"rl:chat:{fan.id}") == 5


async def test_moderation_failures_and_missing_key_return_503(
    client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await initialize_demo()
    secret_text = "private-fan-text-should-not-leak"

    provider_error = ScriptedModerationProvider(
        lambda _text: ModerationProviderError("provider down")
    )
    _, headers_one = await make_fan(name="Error Fan")
    with moderation_provider(provider_error):
        response = await _post_chat(client, headers_one, secret_text)
    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"].lower()
    assert provider_error.calls == [secret_text]
    assert secret_text not in caplog.text

    unexpected = ScriptedModerationProvider(
        lambda _text: RuntimeError("unexpected moderation bug")
    )
    _, headers_two = await make_fan(name="Bug Fan")
    with moderation_provider(unexpected):
        response = await _post_chat(client, headers_two, secret_text)
    assert response.status_code == 503
    assert unexpected.calls == [secret_text]
    assert secret_text not in caplog.text

    # The real Gemini provider without a key fails closed before any network
    # call; no deterministic fallback ever approves the message.
    _, headers_three = await make_fan(name="No Key Fan")
    real_provider = GeminiModerationProvider(api_key="", max_retries=0)
    with moderation_provider(real_provider):
        response = await _post_chat(client, headers_three, secret_text)
    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"].lower()
    assert secret_text not in caplog.text

    assert await _chat_rows() == []
    assert await _outbox_events("chat") == []


async def test_daily_quota_moderation_429_returns_503_without_persisting(
    client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await initialize_demo()
    _, headers = await make_fan(name="Quota Fan")
    secret_text = "private quota fan text"
    quota_payload = {
        "error": {
            "code": 429,
            "status": "RESOURCE_EXHAUSTED",
            "message": "You exceeded your current quota.",
            "details": [
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "quotaMetric": (
                                "generativelanguage.googleapis.com/"
                                "generate_content_free_tier_requests"
                            ),
                            "quotaId": (
                                "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
                            ),
                            "description": (
                                "Generate content requests per day limit exceeded."
                            ),
                        }
                    ],
                },
                {
                    "@type": "type.googleapis.com/google.rpc.RetryInfo",
                    "retryDelay": "300s",
                },
            ],
        }
    }
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, json=quota_payload)

    provider = GeminiModerationProvider(
        api_key="gemini-chat-quota-test-key",
        model="gemini-chat-quota-test-model",
        base_url="https://chat-quota.example.test/v1beta",
        timeout_seconds=5.0,
        max_retries=2,
        transport=httpx.MockTransport(handler),
    )
    caplog.set_level(logging.DEBUG)
    with moderation_provider(provider):
        first = await _post_chat(client, headers, secret_text)
        second = await _post_chat(client, headers, f"{secret_text} again")

    expected_detail = (
        "Chat moderation is temporarily unavailable. Please try again later."
    )
    assert first.status_code == 503
    assert first.json()["detail"] == expected_detail
    assert second.status_code == 503
    assert second.json()["detail"] == expected_detail
    assert len(calls) == 1
    assert "gemini-chat-quota-test-key" not in caplog.text
    assert secret_text not in caplog.text
    assert await _chat_rows() == []
    assert await _outbox_events("chat") == []


async def test_chat_rate_limit_sixth_rejected_per_user_independently(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan_a, headers_a = await make_fan(name="Rate Fan A")
    fan_b, headers_b = await make_fan(name="Rate Fan B")
    provider = ScriptedModerationProvider()

    with moderation_provider(provider):
        responses = [
            await _post_chat(client, headers_a, f"message {index}")
            for index in range(5)
        ]
        assert [response.status_code for response in responses] == [200] * 5
        ids = {response.json()["id"] for response in responses}
        assert len(ids) == 5

        limited = await _post_chat(client, headers_a, "message six")
        assert limited.status_code == 429
        retry_after = limited.headers["retry-after"]
        assert retry_after.isdigit()
        assert 1 <= int(retry_after) <= 10
        assert "too quickly" in limited.json()["detail"].lower()
        assert len(provider.calls) == 5
        assert await get_redis().zcard(f"rl:chat:{fan_a.id}") == 5
        ttl_ms = await get_redis().pttl(f"rl:chat:{fan_a.id}")
        assert 0 < ttl_ms <= 10_000

        other_user = await _post_chat(client, headers_b, "other fan message")
        assert other_user.status_code == 200
        assert await get_redis().zcard(f"rl:chat:{fan_b.id}") == 1

    assert len(await _chat_rows()) == 6
    assert len(await _outbox_events("chat")) == 6


async def test_chat_rate_limit_is_atomic_under_concurrency(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan, headers = await make_fan(name="Concurrent Fan")
    provider = ScriptedModerationProvider()

    with moderation_provider(provider):
        responses = await asyncio.gather(
            *(
                _post_chat(client, headers, f"concurrent message {index}")
                for index in range(10)
            )
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200] * 5 + [429] * 5
    accepted = [response for response in responses if response.status_code == 200]
    rejected = [response for response in responses if response.status_code == 429]
    assert len({response.json()["id"] for response in accepted}) == 5
    for response in rejected:
        retry_after = response.headers["retry-after"]
        assert retry_after.isdigit()
        assert 1 <= int(retry_after) <= 10
    assert len(provider.calls) == 5
    assert await get_redis().zcard(f"rl:chat:{fan.id}") == 5
    assert len(await _chat_rows()) == 5
    assert len(await _outbox_events("chat")) == 5


class _BrokenEvalRedis:
    """Delegate auth revocation checks but fail the Lua limiter call."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def eval(self, *args: Any, **kwargs: Any) -> Any:
        raise RedisError("redis unavailable")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


async def test_chat_redis_unavailable_fails_closed_without_moderation(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    _, headers = await make_fan(name="Redis Down Fan")
    provider = ScriptedModerationProvider()
    real_redis = get_redis()
    previous = app.dependency_overrides.get(get_redis)
    app.dependency_overrides[get_redis] = lambda: _BrokenEvalRedis(real_redis)
    try:
        with moderation_provider(provider):
            response = await _post_chat(client, headers, "hello during outage")
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_redis, None)
        else:
            app.dependency_overrides[get_redis] = previous

    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"].lower()
    assert provider.calls == []
    assert await _chat_rows() == []
    assert await _outbox_events("chat") == []

    # History reads stay available, and chat recovers after Redis returns.
    history = await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat")
    assert history.status_code == 200
    with moderation_provider(provider):
        recovered = await _post_chat(client, headers, "hello after recovery")
    assert recovered.status_code == 200


async def test_chat_history_pagination_order_and_match_scope(
    client: AsyncClient,
) -> None:
    await initialize_demo()
    fan, _ = await make_fan(name="History Fan")
    async with get_session_factory()() as session:
        async with session.begin():
            session.add(
                Match(
                    id="other-match",
                    name="Other Match",
                    format="T20",
                    status="live",
                    is_simulated=True,
                    fencing_token=0,
                )
            )
            await session.flush()
            base = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
            for index in range(5):
                session.add(
                    ChatMessage(
                        id=uuid.uuid4(),
                        match_id=DEMO_MATCH_ID,
                        user_id=fan.id,
                        display_name="History Fan",
                        text=f"message-{index}",
                        moderation_status="accepted",
                        moderation_category="cricket",
                        moderation_reason="ok",
                        created_at=base + timedelta(minutes=index),
                    )
                )
            session.add(
                ChatMessage(
                    id=uuid.uuid4(),
                    match_id="other-match",
                    user_id=fan.id,
                    display_name="History Fan",
                    text="other-match-message",
                    moderation_status="accepted",
                    moderation_category="cricket",
                    moderation_reason="ok",
                    created_at=base,
                )
            )

    base = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
    timestamps = [base + timedelta(minutes=index) for index in range(5)]

    latest = await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat", params={"limit": 2})
    assert latest.status_code == 200
    latest_body = latest.json()
    assert [item["text"] for item in latest_body["messages"]] == [
        "message-3",
        "message-4",
    ]
    assert latest_body["limit"] == 2
    assert latest_body["has_more"] is True
    for item in latest_body["messages"]:
        assert set(item) == {"id", "match_id", "user", "text", "created_at"}
        assert set(item["user"]) == {"name"}
        assert item["user"] == {"name": "History Fan"}
        assert item["match_id"] == DEMO_MATCH_ID

    older = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/chat",
        params={"limit": 2, "before": timestamps[3].isoformat()},
    )
    assert [item["text"] for item in older.json()["messages"]] == [
        "message-1",
        "message-2",
    ]
    assert older.json()["has_more"] is True

    oldest = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/chat",
        params={"limit": 2, "before": timestamps[1].isoformat()},
    )
    assert [item["text"] for item in oldest.json()["messages"]] == ["message-0"]
    assert oldest.json()["has_more"] is False

    forwarded = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/chat",
        params={"limit": 2, "after": timestamps[1].isoformat()},
    )
    assert [item["text"] for item in forwarded.json()["messages"]] == [
        "message-2",
        "message-3",
    ]
    assert forwarded.json()["has_more"] is True

    newest = await client.get(
        f"/api/matches/{DEMO_MATCH_ID}/chat",
        params={"limit": 2, "after": timestamps[3].isoformat()},
    )
    assert [item["text"] for item in newest.json()["messages"]] == ["message-4"]
    assert newest.json()["has_more"] is False

    default = await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat")
    assert [item["text"] for item in default.json()["messages"]] == [
        f"message-{index}" for index in range(5)
    ]
    assert default.json()["limit"] == 50
    assert default.json()["has_more"] is False

    other = await client.get("/api/matches/other-match/chat")
    assert other.status_code == 200
    assert [item["text"] for item in other.json()["messages"]] == [
        "other-match-message"
    ]
    assert other.json()["messages"][0]["match_id"] == "other-match"

    assert (await client.get("/api/matches/unknown-match/chat")).status_code == 404
    for params in (
        {"limit": 0},
        {"limit": 201},
        {"before": "not-a-date"},
        {"after": "not-a-date"},
    ):
        assert (
            await client.get(f"/api/matches/{DEMO_MATCH_ID}/chat", params=params)
        ).status_code == 422

    async with get_session_factory()() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .where(
                ChatMessage.match_id == DEMO_MATCH_ID,
                ChatMessage.moderation_status == "accepted",
            )
        )
    assert count == 5


async def test_chat_message_and_outbox_are_written_in_one_transaction() -> None:
    await initialize_demo()
    fan, _ = await make_fan(name="Atomic Fan")
    factory = get_session_factory()

    with pytest.raises(RuntimeError, match="simulate failure"):
        async with factory() as session:
            async with session.begin():
                await chat_service.create_chat_message(
                    session,
                    match_id=DEMO_MATCH_ID,
                    user_id=fan.id,
                    display_name=fan.name,
                    text="rolled back message",
                    moderation_category="cricket",
                    moderation_reason="ok",
                )
                raise RuntimeError("simulate failure")

    assert await _chat_rows() == []
    assert await _outbox_events("chat") == []

    async with factory() as session:
        async with session.begin():
            item = await chat_service.create_chat_message(
                session,
                match_id=DEMO_MATCH_ID,
                user_id=fan.id,
                display_name=fan.name,
                text="committed message",
                moderation_category="cricket",
                moderation_reason="ok",
            )

    rows = await _chat_rows()
    events = await _outbox_events("chat")
    assert len(rows) == 1
    assert len(events) == 1
    assert rows[0].id == item.id
    event = events[0]
    assert event.cycle_id == await _live_cycle_id()
    assert event.payload["type"] == "chat"
    assert event.payload["message"]["id"] == str(item.id)
    assert event.payload["message"]["text"] == "committed message"
    assert event.payload["message"]["user"] == {"name": "Atomic Fan"}
    parsed = ChatMessageItem.model_validate(event.payload["message"])
    assert parsed.created_at == item.created_at
