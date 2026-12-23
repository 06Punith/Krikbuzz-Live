from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.match import MatchCycle


class Innings(Base):
    """Innings score projection plus current striker/bowler state.

    Raw ``balls`` remain the source of truth. These columns are updated in the
    same transaction as each delivery for cheap match-list reads and so a
    restarted simulator can resume without keeping history in process memory.
    """

    __tablename__ = "innings"
    __table_args__ = (
        UniqueConstraint("cycle_id", "innings_number", name="uq_innings_cycle_number"),
        CheckConstraint("innings_number IN (1, 2)", name="innings_number_valid"),
        CheckConstraint("status IN ('in_progress', 'completed')", name="status_valid"),
        CheckConstraint(
            "(status = 'in_progress' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="completion_timestamp_matches_status",
        ),
        CheckConstraint("total_runs >= 0", name="total_runs_non_negative"),
        CheckConstraint("wickets BETWEEN 0 AND 10", name="wickets_range"),
        CheckConstraint("legal_balls BETWEEN 0 AND 120", name="legal_balls_range"),
        CheckConstraint(
            "extras_wides >= 0 AND extras_no_balls >= 0 AND "
            "extras_byes >= 0 AND extras_leg_byes >= 0",
            name="extras_non_negative",
        ),
        CheckConstraint("target IS NULL OR target >= 1", name="target_positive"),
        CheckConstraint(
            "next_batting_order BETWEEN 3 AND 12",
            name="next_batting_order_range",
        ),
        Index(
            "uq_innings_one_live_per_cycle",
            "cycle_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
        Index("ix_innings_cycle_id", "cycle_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cycle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_cycles.id", ondelete="CASCADE"),
        nullable=False,
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    batting_team_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("teams.id"), nullable=False
    )
    bowling_team_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("teams.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="in_progress", server_default="in_progress"
    )
    target: Mapped[int | None] = mapped_column(Integer, nullable=True)

    total_runs: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    wickets: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    legal_balls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extras_wides: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extras_no_balls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extras_byes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    extras_leg_byes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    current_striker_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=True
    )
    non_striker_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=True
    )
    current_bowler_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=True
    )
    next_batting_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=3, server_default="3"
    )

    result_summary: Mapped[str | None] = mapped_column(String(240), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    cycle: Mapped[MatchCycle] = relationship(back_populates="innings")
    balls: Mapped[list[Ball]] = relationship(
        back_populates="innings",
        cascade="all, delete-orphan",
        order_by="Ball.seq",
    )


class Ball(Base):
    """One persisted delivery. Every scorecard can be rebuilt from these rows."""

    __tablename__ = "balls"
    __table_args__ = (
        UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
        UniqueConstraint(
            "innings_id",
            "over_number",
            "delivery_in_over",
            name="uq_balls_innings_over_delivery",
        ),
        # PostgreSQL sequence-backed identity: never reset between match cycles.
        Index("ix_balls_innings_seq", "innings_id", "seq"),
        Index("ix_balls_cycle_id", "cycle_id"),
        Index(
            "uq_balls_innings_over_legal_position",
            "innings_id",
            "over_number",
            "legal_ball_in_over",
            unique=True,
            postgresql_where=text("is_legal"),
        ),
        CheckConstraint("innings_number IN (1, 2)", name="innings_number_valid"),
        CheckConstraint("over_number BETWEEN 1 AND 20", name="over_number_range"),
        CheckConstraint("delivery_in_over >= 1", name="delivery_in_over_positive"),
        CheckConstraint(
            "(is_legal = true AND legal_ball_in_over BETWEEN 1 AND 6) OR "
            "(is_legal = false AND legal_ball_in_over IS NULL)",
            name="legal_position_valid",
        ),
        CheckConstraint("batter_runs IN (0, 1, 2, 3, 4, 6)", name="batter_runs_valid"),
        CheckConstraint("extra_runs >= 0", name="extra_runs_non_negative"),
        CheckConstraint("total_runs = batter_runs + extra_runs", name="total_runs_sum"),
        CheckConstraint(
            "extra_type IS NULL OR extra_type IN ('wide', 'no_ball', 'bye', 'leg_bye')",
            name="extra_type_valid",
        ),
        CheckConstraint(
            "delivery_type IN "
            "('dot', 'runs', 'four', 'six', 'wide', 'no_ball', 'bye', "
            "'leg_bye', 'wicket')",
            name="delivery_type_valid",
        ),
        CheckConstraint(
            "(extra_type IS NULL AND extra_runs = 0) OR "
            "(extra_type IS NOT NULL AND extra_runs >= 1)",
            name="extra_runs_match_type",
        ),
        CheckConstraint(
            "(extra_type IN ('wide', 'no_ball') AND is_legal = false) OR "
            "((extra_type IS NULL OR extra_type IN ('bye', 'leg_bye')) "
            "AND is_legal = true)",
            name="legality_matches_extra",
        ),
        CheckConstraint(
            "extra_type IS DISTINCT FROM 'wide' OR batter_runs = 0",
            name="wide_has_no_batter_runs",
        ),
        CheckConstraint(
            "wicket_type IS NULL OR wicket_type IN "
            "('bowled', 'caught', 'lbw', 'run_out', 'stumped', 'hit_wicket')",
            name="wicket_type_valid",
        ),
        CheckConstraint(
            "(is_wicket = true AND wicket_type IS NOT NULL "
            "AND dismissed_batter_id IS NOT NULL) OR "
            "(is_wicket = false AND wicket_type IS NULL "
            "AND dismissed_batter_id IS NULL)",
            name="wicket_fields_consistent",
        ),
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
    )
    innings_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=False), nullable=False)
    over_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    delivery_in_over: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    legal_ball_in_over: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    batter_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=False
    )
    non_striker_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=False
    )
    bowler_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=False
    )
    batter_runs: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    extra_runs: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    total_runs: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    extra_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    delivery_type: Mapped[str] = mapped_column(String(16), nullable=False)
    is_legal: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_wicket: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    wicket_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    dismissed_batter_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("players.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    innings: Mapped[Innings] = relationship(back_populates="balls")


class OutboxEvent(Base):
    """Transactional outbox rows; Phase 3 publishes these to Redis."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("ball_id", name="uq_outbox_events_ball_id"),
        CheckConstraint(
            "event_type IN ('match_started', 'cycle_started', 'cycle_completed', "
            "'innings_started', 'innings_completed', 'ball', 'chat', "
            "'leaderboard', 'commentary', 'innings_summary')",
            name="event_type_valid",
        ),
        Index("ix_outbox_events_match_seq", "match_id", "seq"),
        Index(
            "ix_outbox_events_unpublished",
            "id",
            postgresql_where=text("published_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(always=False), primary_key=True
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_cycles.id", ondelete="CASCADE"),
        nullable=True,
    )
    ball_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("balls.id", ondelete="CASCADE"),
        nullable=True,
    )
    seq: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
