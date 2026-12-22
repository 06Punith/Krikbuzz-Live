"""Persistent moderated chat: history queries and atomic message + outbox writes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.engagement import ChatMessage
from app.models.match import Match, MatchCycle
from app.models.scoring import OutboxEvent
from app.schemas.engagement import ChatHistoryResponse, ChatMessageItem, ChatUser


class ChatMatchNotFoundError(LookupError):
    def __init__(self, match_id: str) -> None:
        super().__init__(f"Match {match_id!r} was not found")
        self.match_id = match_id


def chat_message_item(message: ChatMessage) -> ChatMessageItem:
    return ChatMessageItem(
        id=message.id,
        match_id=message.match_id,
        user=ChatUser(name=message.display_name),
        text=message.text,
        created_at=message.created_at,
    )


def chat_event_payload(item: ChatMessageItem) -> dict[str, Any]:
    return {"type": "chat", "message": item.model_dump(mode="json")}


async def require_match(session: AsyncSession, match_id: str) -> None:
    exists = await session.scalar(select(Match.id).where(Match.id == match_id))
    if exists is None:
        raise ChatMatchNotFoundError(match_id)


async def get_chat_history(
    session: AsyncSession,
    match_id: str,
    *,
    limit: int = 50,
    before: datetime | None = None,
    after: datetime | None = None,
) -> ChatHistoryResponse:
    await require_match(session, match_id)
    if before is not None and before.tzinfo is None:
        before = before.replace(tzinfo=UTC)
    if after is not None and after.tzinfo is None:
        after = after.replace(tzinfo=UTC)

    base = select(ChatMessage).where(
        ChatMessage.match_id == match_id,
        ChatMessage.moderation_status == "accepted",
    )
    if before is not None:
        base = base.where(ChatMessage.created_at < before)
    if after is not None:
        base = base.where(ChatMessage.created_at > after)
        stmt = base.order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
    else:
        stmt = base.order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
    rows = list(await session.scalars(stmt.limit(limit + 1)))
    has_more = len(rows) > limit
    rows = rows[:limit]
    if after is None:
        rows.reverse()
    return ChatHistoryResponse(
        messages=[chat_message_item(row) for row in rows],
        limit=limit,
        has_more=has_more,
    )


async def create_chat_message(
    session: AsyncSession,
    *,
    match_id: str,
    user_id: uuid.UUID,
    display_name: str,
    text: str,
    moderation_category: str,
    moderation_reason: str,
) -> ChatMessageItem:
    # The message and its outbox row are inserted in the caller's single
    # transaction so no accepted message can exist without a realtime event and
    # no event can be published for a rolled-back message.
    cycle_id = await session.scalar(
        select(MatchCycle.id)
        .where(MatchCycle.match_id == match_id, MatchCycle.status == "live")
        .order_by(MatchCycle.cycle_number.desc())
        .limit(1)
    )
    created_at = datetime.now(UTC)
    message = ChatMessage(
        id=uuid.uuid4(),
        match_id=match_id,
        user_id=user_id,
        display_name=display_name,
        text=text,
        moderation_status="accepted",
        moderation_category=moderation_category,
        moderation_reason=moderation_reason,
        created_at=created_at,
    )
    session.add(message)
    item = chat_message_item(message)
    session.add(
        OutboxEvent(
            match_id=match_id,
            cycle_id=cycle_id,
            event_type="chat",
            payload=chat_event_payload(item),
        )
    )
    await session.flush()
    return item
