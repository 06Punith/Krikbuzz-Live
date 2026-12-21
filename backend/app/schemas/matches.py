from __future__ import annotations

from pydantic import BaseModel


class MatchListItem(BaseModel):
    """Match summary returned by GET /api/matches.

    Phase 1 has no matches persisted yet, so the list is empty. Phase 2 extends
    this schema with live score fields while remaining backward compatible.
    """

    id: str
    name: str
    status: str
    format: str = "T20"
    is_simulated: bool = True
