from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.scoring import Innings


class Match(Base):
    """A match container; ``demo`` keeps this ID across every cycle."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("status IN ('live', 'completed')", name="status_valid"),
        CheckConstraint("fencing_token >= 0", name="fencing_token_non_negative"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    format: Mapped[str] = mapped_column(
        String(16), nullable=False, default="T20", server_default="T20"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="live", server_default="live"
    )
    is_simulated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Monotonic simulator ownership token. A simulator write is accepted only
    # when this equals the fencing token from its current Redis lease.
    fencing_token: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    cycles: Mapped[list[MatchCycle]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
        order_by="MatchCycle.cycle_number",
    )
    teams: Mapped[list[Team]] = relationship(
        back_populates="match",
        cascade="all, delete-orphan",
        order_by="Team.display_order",
    )


class MatchCycle(Base):
    """One complete T20 match episode; older cycles and balls are preserved."""

    __tablename__ = "match_cycles"
    __table_args__ = (
        UniqueConstraint(
            "match_id", "cycle_number", name="uq_match_cycles_match_cycle"
        ),
        CheckConstraint("cycle_number >= 1", name="cycle_number_positive"),
        CheckConstraint("status IN ('live', 'completed')", name="status_valid"),
        CheckConstraint(
            "(status = 'live' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="completion_timestamp_matches_status",
        ),
        # Immediate rollover keeps at most one live cycle per match even if two
        # writers race to initialize or complete a cycle.
        Index(
            "uq_match_cycles_one_live",
            "match_id",
            unique=True,
            postgresql_where=text("status = 'live'"),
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
    cycle_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="live", server_default="live"
    )
    result_summary: Mapped[str | None] = mapped_column(String(240), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    match: Mapped[Match] = relationship(back_populates="cycles")
    innings: Mapped[list[Innings]] = relationship(
        back_populates="cycle",
        cascade="all, delete-orphan",
        order_by="Innings.innings_number",
    )


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("match_id", "short_name", name="uq_teams_match_short_name"),
        UniqueConstraint(
            "match_id", "display_order", name="uq_teams_match_display_order"
        ),
        CheckConstraint("display_order >= 0", name="display_order_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    short_name: Mapped[str] = mapped_column(String(8), nullable=False)
    display_order: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    match: Mapped[Match] = relationship(back_populates="teams")
    players: Mapped[list[Player]] = relationship(
        back_populates="team",
        cascade="all, delete-orphan",
        order_by="Player.batting_order",
    )


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (
        UniqueConstraint(
            "team_id", "batting_order", name="uq_players_team_batting_order"
        ),
        UniqueConstraint("team_id", "name", name="uq_players_team_name"),
        CheckConstraint(
            "role IN ('batter', 'bowler', 'all_rounder', 'wicketkeeper')",
            name="role_valid",
        ),
        CheckConstraint("batting_order BETWEEN 1 AND 11", name="batting_order_range"),
        CheckConstraint(
            "bowling_order IS NULL OR bowling_order BETWEEN 1 AND 10",
            name="bowling_order_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    batting_order: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # Lower values are preferred bowling options; NULL means not a bowler.
    bowling_order: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    team: Mapped[Team] = relationship(back_populates="players")
