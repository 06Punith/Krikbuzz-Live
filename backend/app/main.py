from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.redis import check_redis, close_redis, get_redis
from app.db.session import check_database, dispose_database
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.realtime.hub import RealtimeHub
from app.realtime.websocket import router as realtime_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    # Raises on unsafe configuration, which stops the process with a clear error.
    settings.validate_runtime()
    app.state.realtime_hub = RealtimeHub(
        get_redis(),
        buffer_limit=settings.websocket_buffer_limit,
        channel_prefix=settings.realtime_channel_prefix,
    )
    logger.info(
        "Starting %s v%s environment=%s",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )

    db_probe, redis_probe = await asyncio.gather(
        check_database(), check_redis(), return_exceptions=True
    )
    if isinstance(db_probe, BaseException):
        logger.warning(
            "Database not reachable at startup (%s); readiness will report degraded",
            type(db_probe).__name__,
        )
    if isinstance(redis_probe, BaseException):
        logger.warning(
            "Redis not reachable at startup (%s); readiness will report degraded",
            type(redis_probe).__name__,
        )

    try:
        yield
    finally:
        logger.info("Shutting down %s", settings.app_name)
        hub: RealtimeHub | None = getattr(app.state, "realtime_hub", None)
        if hub is not None:
            await hub.close()
        await close_redis()
        await dispose_database()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Live cricket match centre API: authentication, cricket scoring, "
            "realtime delivery, predictions, moderated chat and grounded AI."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )

    # Starlette applies the last added middleware first. Request context is
    # outermost so even CORS preflight and error responses carry X-Request-ID.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(
        SecurityHeadersMiddleware,
        path_prefix=settings.api_prefix,
        hsts=settings.environment == "production",
    )
    app.add_middleware(RequestContextMiddleware)

    app.include_router(api_router, prefix=settings.api_prefix)
    # The WebSocket live feed path is frozen at /ws (outside the /api prefix).
    app.include_router(realtime_router)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "health": f"{settings.api_prefix}/health",
            "docs": "/docs",
        }

    return app


app = create_app()
