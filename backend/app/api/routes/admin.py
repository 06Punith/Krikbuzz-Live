from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.admin import AdminOverview, UserRoleCounts

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get(
    "/overview",
    response_model=AdminOverview,
    summary="Administrator overview (admin only)",
)
async def admin_overview(
    _admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> AdminOverview:
    rows = (
        await session.execute(
            select(User.role, func.count(User.id)).group_by(User.role)
        )
    ).all()
    counts = {str(role): int(count) for role, count in rows}
    fans = counts.get("fan", 0)
    admins = counts.get("admin", 0)
    return AdminOverview(
        users=UserRoleCounts(total=fans + admins, fans=fans, admins=admins),
        environment=get_settings().environment,
        server_time_utc=datetime.now(UTC),
    )
