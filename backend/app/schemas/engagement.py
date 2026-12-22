"""Pydantic request/response contracts for predictions, leaderboard and chat."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PredictionBucket = Literal["0-5", "6-10", "11+"]


class PredictionRequest(BaseModel):
    """Frozen submission body: ``{innings, over, bucket}``."""

    model_config = ConfigDict(extra="ignore")

    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=1, le=20)
    bucket: PredictionBucket


class PredictionItem(BaseModel):
    id: uuid.UUID
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    innings_id: uuid.UUID
    innings_number: int
    over_number: int
    bucket: PredictionBucket
    status: Literal["pending", "scored"]
    points: int | None = None
    is_exact: bool | None = None
    is_correct: bool | None = None
    actual_runs: int | None = None
    actual_bucket: str | None = None
    created_at: datetime
    scored_at: datetime | None = None


class PredictionStateResponse(BaseModel):
    match_id: str
    cycle_id: uuid.UUID | None = None
    cycle_number: int | None = None
    innings_id: uuid.UUID | None = None
    innings_number: int | None = None
    # The one over currently open for predictions (the next upcoming over).
    # ``None`` when the match has no live innings or the innings is finished.
    open_over: int | None = None
    open_over_state: Literal["open", "submitted", "unavailable"] = "unavailable"
    my_prediction: PredictionItem | None = None
    last_settled: PredictionItem | None = None
    history: list[PredictionItem] = Field(default_factory=list)
    # Cumulative scored points for this fan across the match's cycles.
    total_points: int = 0


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: uuid.UUID
    name: str
    total_points: int
    predictions_made: int
    exact_predictions: int
    correct_predictions: int
    accuracy: float


class LeaderboardResponse(BaseModel):
    match_id: str
    entries: list[LeaderboardEntry]
    total: int
    limit: int | None = None
    offset: int = 0
    current_user: LeaderboardEntry | None = None


class ChatMessageRequest(BaseModel):
    """Only ``text`` is accepted from the client; identity comes from the JWT."""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(min_length=1, max_length=280)

    @field_validator("text", mode="before")
    @classmethod
    def sanitize_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        # Collapse line breaks/tabs to ordinary spaces and drop control
        # characters. React escapes the stored text on render; no HTML is
        # ever interpreted by the API or frontend.
        cleaned = value.replace("\r\n", " ").replace("\r", " ")
        cleaned = cleaned.replace("\n", " ").replace("\t", " ")
        cleaned = "".join(
            char for char in cleaned if ord(char) >= 32 and ord(char) != 127
        )
        return " ".join(cleaned.split())


class ChatUser(BaseModel):
    name: str


class ChatMessageItem(BaseModel):
    id: uuid.UUID
    match_id: str
    user: ChatUser
    text: str
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    messages: list[ChatMessageItem]
    limit: int
    has_more: bool = False
