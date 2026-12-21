"""Entrypoint for the autonomous demo simulator worker (``python -m ...``)."""

from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.redis import close_redis, get_redis
from app.db.session import dispose_database, get_session_factory
from app.simulator.runner import DemoSimulator

logger = logging.getLogger(__name__)


async def _main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    simulator = DemoSimulator(
        session_factory=get_session_factory(),
        redis=get_redis(),
        settings=settings,
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, simulator.request_stop)
        except (NotImplementedError, RuntimeError):
            # Windows development shells do not support add_signal_handler.
            signal.signal(sig, lambda *_: simulator.request_stop())

    logger.info(
        "Starting autonomous demo simulator (interval=%.2fs, lease_ttl=%.1fs)",
        settings.simulator_interval_seconds,
        settings.simulator_lease_ttl_seconds,
    )
    try:
        await simulator.run()
    finally:
        logger.info(
            "Simulator stopped after %s persisted deliveries", simulator.deliveries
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
