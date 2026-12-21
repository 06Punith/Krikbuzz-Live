from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db.redis import check_redis
from app.db.session import check_database

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health", summary="Liveness probe")
async def health() -> dict[str, str]:
    # The competition contract requires exactly this body.
    return {"status": "ok"}


@router.get("/health/ready", summary="Readiness probe (database + Redis)")
async def readiness() -> JSONResponse:
    checks: dict[str, str] = {}
    try:
        await check_database()
        checks["database"] = "ok"
    except Exception as exc:
        logger.warning("Readiness: database check failed (%s)", type(exc).__name__)
        checks["database"] = "unavailable"
    try:
        await check_redis()
        checks["redis"] = "ok"
    except Exception as exc:
        logger.warning("Readiness: redis check failed (%s)", type(exc).__name__)
        checks["redis"] = "unavailable"

    ready = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ok" if ready else "degraded", "checks": checks},
    )
