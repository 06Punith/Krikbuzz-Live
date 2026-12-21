from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class UserRoleCounts(BaseModel):
    total: int
    fans: int
    admins: int


class AdminOverview(BaseModel):
    users: UserRoleCounts
    environment: str
    server_time_utc: datetime
