"""Pydantic request/response contracts for grounded AI features."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

AiProvider = Literal["gemini", "groq", "fallback"]


class CommentaryItem(BaseModel):
    id: uuid.UUID
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    ball_id: uuid.UUID
    innings_id: uuid.UUID
    innings_number: int
    over_number: int
    delivery_in_over: int
    seq: int
    text: str
    provider: AiProvider
    model: str | None = None
    is_fallback: bool
    created_at: datetime


class CommentaryResponse(BaseModel):
    match_id: str
    commentary: list[CommentaryItem] = Field(default_factory=list)
    limit: int
    has_more: bool = False


class InningsSummaryItem(BaseModel):
    id: uuid.UUID
    match_id: str
    cycle_id: uuid.UUID
    cycle_number: int
    innings_id: uuid.UUID
    innings_number: int
    highlights: list[str]
    provider: AiProvider
    model: str | None = None
    is_fallback: bool
    created_at: datetime


class InningsSummaryResponse(BaseModel):
    match_id: str
    summaries: list[InningsSummaryItem] = Field(default_factory=list)
    limit: int


class AskRequest(BaseModel):
    """Only ``question`` is accepted; identity comes from the JWT."""

    model_config = {"extra": "ignore"}

    question: str = Field(min_length=1, max_length=500)

    @field_validator("question", mode="before")
    @classmethod
    def sanitize_question(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.replace("\r\n", " ").replace("\r", " ")
        cleaned = cleaned.replace("\n", " ").replace("\t", " ")
        cleaned = "".join(
            char for char in cleaned if ord(char) >= 32 and ord(char) != 127
        )
        return " ".join(cleaned.split())


class AskResponse(BaseModel):
    match_id: str
    question: str
    answer: str
    intent: str | None = None
    provider: AiProvider
    is_fallback: bool
    refused: bool = False
