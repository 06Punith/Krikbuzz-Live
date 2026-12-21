"""Entrypoint for the transactional outbox publisher worker."""

from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.redis import close_redis, get_redis
from app.db.session import dispose_database, get_session_factory
from app.realtime.outbox_publisher import OutboxPublisher

logger = logging.getLogger(__name__)


async def _main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    publisher = OutboxPublisher(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=settings,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, publisher.request_stop)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, lambda *_: publisher.request_stop())

    logger.info(
        "Starting outbox publisher (poll=%.2fs, batch=%s)",
        settings.outbox_poll_interval_seconds,
        settings.outbox_batch_size,
    )
    try:
        await publisher.run()
    finally:
        logger.info(
            "Outbox publisher stopped after %s published events", publisher.published
        )
        await close_redis()
        await dispose_database()


def main() -> None:
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
