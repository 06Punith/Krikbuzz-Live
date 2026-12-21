from __future__ import annotations

from fastapi import APIRouter

from app.schemas.matches import MatchListItem

router = APIRouter(prefix="/matches", tags=["matches"])


@router.get(
    "",
    response_model=list[MatchListItem],
    summary="List matches",
)
async def list_matches() -> list[MatchListItem]:
    # The cricket engine and demo simulator arrive in Phase 2. Returning an
    # honest empty list keeps the endpoint and frontend connected without
    # fabricating match data.
    return []
