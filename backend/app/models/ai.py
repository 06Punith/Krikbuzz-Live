"""Persistent AI job queue and grounded AI results (Phase 5).

The queue is durable PostgreSQL state so AI work is decoupled from ball
delivery and survives worker/API restarts. Results are idempotent: one
commentary row per ball and one summary row per innings.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

AI_JOB_KINDS = ("commentary", "innings_summary")
AI_JOB_STATUSES = ("pending", "processing", "completed", "failed")
AI_PROVIDERS = ("gemini", "groq", "fallback")
MAX_COMMENTARY_LENGTH = 700
MAX_SUMMARY_HIGHLIGHT_LENGTH = 240
SUMMARY_HIGHLIGHT_COUNT = 3


class AiJob(Base):
    """One durable background AI task, claimed with a renewable DB lease."""

    __tablename__ = "ai_jobs"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('commentary', 'innings_summary')",
            name="kind_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "(kind = 'commentary' AND ball_id IS NOT NULL AND innings_id IS NULL) "
            "OR (kind = 'innings_summary' AND innings_id IS NOT NULL "
            "AND ball_id IS NULL)",
            name="target_consistent",
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_ai_jobs_claim", "status", "available_at", "id"),
        Index("ix_ai_jobs_match_created", "match_id", "created_at"),
        Index(
            "uq_ai_jobs_commentary_ball",
            "ball_id",
            unique=True,
            postgresql_where=text("kind = 'commentary'"),
        ),
        Index(
            "uq_ai_jobs_innings_summary",
            "innings_id",
            unique=True,
            postgresql_where=text("kind = 'innings_summary'"),
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    cycle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_cycles.id", ondelete="CASCADE"),
        nullable=False,
    )
    ball_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("balls.id", ondelete="CASCADE"),
        nullable=True,
    )
    innings_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("innings.id", ondelete="CASCADE"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AiCommentary(Base):
    """Grounded commentary text for one persisted ball (idempotent by ball)."""

    __tablename__ = "ai_commentary"
    __table_args__ = (
        CheckConstraint(
            "char_length(text) BETWEEN 1 AND 700",
            name="text_length_valid",
        ),
        CheckConstraint(
            "provider IN ('gemini', 'groq', 'fallback')",
            name="provider_valid",
        ),
        Index("ix_ai_commentary_match_seq", "match_id", "seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    cycle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_cycles.id", ondelete="CASCADE"),
        nullable=False,
    )
    ball_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("balls.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    innings_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("innings.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    delivery_in_over: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    text: Mapped[str] = mapped_column(String(MAX_COMMENTARY_LENGTH), nullable=False)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class InningsSummary(Base):
    """Exactly three grounded highlights for one completed innings."""

    __tablename__ = "innings_summaries"
    __table_args__ = (
        CheckConstraint(
            "jsonb_array_length(highlights) = 3",
            name="highlights_three",
        ),
        CheckConstraint(
            "provider IN ('gemini', 'groq', 'fallback')",
            name="provider_valid",
        ),
        Index("ix_innings_summaries_match_created", "match_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    cycle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_cycles.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("innings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    highlights: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
