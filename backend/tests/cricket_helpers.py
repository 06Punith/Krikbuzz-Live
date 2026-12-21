"""Shared setup helpers for Phase 2 scoring and simulator tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.db.session import get_session_factory
from app.models.match import MatchCycle, Player, Team
from app.models.scoring import Ball, Innings
from app.services.cricket_engine import DeliverySpec
from app.services.scoring_service import (
    DeliveryContext,
    RecordedDelivery,
    ensure_demo_match,
    generate_delivery,
    record_delivery,
)
from app.simulator.demo_data import DEMO_MATCH_ID


async def initialize_demo() -> None:
    async with get_session_factory()() as session:
        async with session.begin():
            await ensure_demo_match(session)


async def deliver(
    spec: DeliverySpec | None = None,
    *,
    chooser: Callable[[DeliveryContext], DeliverySpec] | None = None,
    match_id: str = DEMO_MATCH_ID,
    fencing_token: int | None = None,
) -> RecordedDelivery:
    async with get_session_factory()() as session:
        async with session.begin():
            if chooser is not None:
                return await generate_delivery(
                    session,
                    match_id,
                    chooser,
                    fencing_token=fencing_token,
                )
            assert spec is not None
            return await record_delivery(
                session,
                match_id,
                spec,
                fencing_token=fencing_token,
            )


async def deliver_sequence(
    specs: Sequence[DeliverySpec],
    *,
    match_id: str = DEMO_MATCH_ID,
) -> list[RecordedDelivery]:
    recorded: list[RecordedDelivery] = []
    async with get_session_factory()() as session:
        async with session.begin():
            for spec in specs:
                recorded.append(await record_delivery(session, match_id, spec))
    return recorded


async def count_rows(model: type[Any]) -> int:
    async with get_session_factory()() as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def load_demo_teams() -> list[Team]:
    async with get_session_factory()() as session:
        teams = await session.scalars(
            select(Team)
            .options(selectinload(Team.players))
            .where(Team.match_id == DEMO_MATCH_ID)
            .order_by(Team.display_order)
        )
        loaded = list(teams.unique().all())
        session.expunge_all()
        return loaded


async def load_cycle(cycle_number: int) -> MatchCycle | None:
    async with get_session_factory()() as session:
        cycle = await session.scalar(
            select(MatchCycle).where(
                MatchCycle.match_id == DEMO_MATCH_ID,
                MatchCycle.cycle_number == cycle_number,
            )
        )
        if cycle is not None:
            session.expunge(cycle)
        return cycle


async def load_innings_rows(cycle_number: int | None = None) -> list[Innings]:
    async with get_session_factory()() as session:
        query = (
            select(Innings)
            .join(MatchCycle, Innings.cycle_id == MatchCycle.id)
            .where(MatchCycle.match_id == DEMO_MATCH_ID)
            .order_by(MatchCycle.cycle_number, Innings.innings_number)
        )
        if cycle_number is not None:
            query = query.where(MatchCycle.cycle_number == cycle_number)
        rows = list(await session.scalars(query))
        session.expunge_all()
        return rows


async def load_ball_rows() -> list[Ball]:
    async with get_session_factory()() as session:
        rows = list(
            await session.scalars(
                select(Ball).where(Ball.match_id == DEMO_MATCH_ID).order_by(Ball.seq)
            )
        )
        session.expunge_all()
        return rows


async def load_live_innings() -> Innings:
    async with get_session_factory()() as session:
        innings = await session.scalar(
            select(Innings)
            .join(MatchCycle, Innings.cycle_id == MatchCycle.id)
            .where(
                MatchCycle.match_id == DEMO_MATCH_ID,
                MatchCycle.status == "live",
                Innings.status == "in_progress",
            )
            .with_for_update()
        )
        assert innings is not None
        session.expunge(innings)
        return innings


async def load_players_by_team() -> dict[str, list[Player]]:
    teams = await load_demo_teams()
    return {team.short_name: list(team.players) for team in teams}
