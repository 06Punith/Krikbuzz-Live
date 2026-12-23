from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import admin, ai, auth, engagement, health, matches

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(matches.router)
api_router.include_router(engagement.router)
api_router.include_router(ai.router)
