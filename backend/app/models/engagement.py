from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

PREDICTION_BUCKETS = ("0-5", "6-10", "11+")
MAX_CHAT_MESSAGE_LENGTH = 280


class Prediction(Base):
    """One locked bucket prediction for a fan, innings and upcoming over."""

    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "match_id",
            "cycle_id",
            "innings_number",
            "over_number",
            name="uq_predictions_user_match_cycle_innings_over",
        ),
        CheckConstraint("innings_number IN (1, 2)", name="innings_number_valid"),
        CheckConstraint("over_number BETWEEN 1 AND 20", name="over_number_range"),
        CheckConstraint(
            "bucket IN ('0-5', '6-10', '11+')",
            name="bucket_valid",
        ),
        Index(
            "ix_predictions_match_innings_over",
            "match_id",
            "innings_id",
            "over_number",
        ),
        Index(
            "ix_predictions_user_match_created",
            "user_id",
            "match_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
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
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bucket: Mapped[str] = mapped_column(String(5), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    settled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class PredictionScore(Base):
    """Immutable settlement result; one row per prediction (exactly once)."""

    __tablename__ = "prediction_scores"
    __table_args__ = (
        UniqueConstraint("prediction_id", name="uq_prediction_scores_prediction_id"),
        UniqueConstraint(
            "match_id",
            "cycle_id",
            "innings_number",
            "over_number",
            "user_id",
            name="uq_prediction_scores_fan_over",
        ),
        CheckConstraint("actual_runs >= 0", name="actual_runs_non_negative"),
        CheckConstraint(
            "predicted_bucket IN ('0-5', '6-10', '11+')",
            name="predicted_bucket_valid",
        ),
        CheckConstraint(
            "actual_bucket IN ('0-5', '6-10', '11+')",
            name="actual_bucket_valid",
        ),
        CheckConstraint("points IN (0, 3, 10)", name="points_valid"),
        CheckConstraint(
            "(is_exact = true AND points = 10) OR "
            "(is_exact = false AND points IN (0, 3))",
            name="exact_points_consistent",
        ),
        CheckConstraint(
            "is_correct = (points > 0)",
            name="correct_points_consistent",
        ),
        Index("ix_prediction_scores_match_user", "match_id", "user_id"),
        Index("ix_prediction_scores_match_points", "match_id", "points"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    prediction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("predictions.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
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
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    predicted_bucket: Mapped[str] = mapped_column(String(5), nullable=False)
    actual_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_bucket: Mapped[str] = mapped_column(String(5), nullable=False)
    points: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_exact: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ChatMessage(Base):
    """A persisted, accepted fan chat message."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(
            "char_length(text) BETWEEN 1 AND 280",
            name="text_length_valid",
        ),
        CheckConstraint(
            "moderation_status = 'accepted'",
            name="moderation_status_valid",
        ),
        Index(
            "ix_chat_messages_match_created",
            "match_id",
            "created_at",
            "id",
        ),
        Index("ix_chat_messages_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Snapshot for display/audit; the live user relation remains the source of
    # identity and the response never exposes private account fields.
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    text: Mapped[str] = mapped_column(String(280), nullable=False)
    moderation_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="accepted", server_default="accepted"
    )
    moderation_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    moderation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
