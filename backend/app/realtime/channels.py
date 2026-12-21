"""Redis channel and health key names shared by the realtime pipeline.

Redis is only the live distribution layer; PostgreSQL outbox rows remain the
durable record behind every message sent on these channels.
"""

from __future__ import annotations

MATCH_CHANNEL_PREFIX = "krikbuzz:match"
OUTBOX_HEARTBEAT_KEY = "krikbuzz:outbox:heartbeat"


def match_channel(match_id: str, *, prefix: str = MATCH_CHANNEL_PREFIX) -> str:
    """Return the single Redis Pub/Sub channel for a match.

    Redis Pub/Sub is global across logical databases, so a configurable prefix
    keeps environments sharing a Redis server (e.g. tests vs local dev stack)
    from receiving each other's channels.
    """
    return f"{prefix}:{match_id}:events"
